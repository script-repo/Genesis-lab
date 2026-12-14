"""Fixed-layout signed capsule. No archive member is ever extracted to a supplied path."""

import hashlib
import io
import json
import os
import subprocess
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import rfc8785

from .formula import unique_keys
from .memory import uid

TABLES = (
    "agents",
    "policies",
    "problems",
    "attempts",
    "memories",
    "events",
    "panels",
    "learners",
)
FILES = {*(f"{k}.jsonl" for k in TABLES), "study.json", "replay.json"}
MANIFEST = "manifest.json"
SIGNATURE = MANIFEST + ".minisig"
LIMIT = 256 * 1024 * 1024
ROW = 2 * 1024 * 1024


def require(ok):
    if not ok:
        raise ValueError("Capsule integrity or compatibility check failed")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return rfc8785.dumps(value)


def metadata(files):
    return {
        k: {
            "bytes": len(v),
            "sha256": sha(v),
            "rows": v.count(b"\n") if k.endswith(".jsonl") else 1,
        }
        for k, v in files.items()
    }


def manifest(files, study, replay):
    meta = metadata(files)
    return {
        "format": "genesis/1",
        "generator": "workshop-v1"
        if study.get("curriculum") == 2
        else "curriculum-v1"
        if "curriculum" in study
        else "formula-v1",
        "scorer": "exact-12-v1",
        "study": study["id"],
        "model": sha(encode(study["model"])),
        "template": replay["template"],
        "active": replay["active"],
        "members": meta,
        "logical": sha(encode({k: v["sha256"] for k, v in meta.items()})),
        "excluded": [
            "credentials",
            "machine settings",
            "remote ledger",
            "raw prose",
            "seed",
        ],
    }


def run(*args, limit=LIMIT):
    with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:
        try:
            out = proc.stdout.read(limit + 1)
            require(len(out) <= limit and proc.wait() == 0)
            return out
        finally:
            if proc.poll() is None:
                proc.kill()


def pack(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))
    require(buf.tell() <= LIMIT)
    return buf.getvalue()


def unpack(data):
    # Inspect physical USTAR headers to reject PAX, GNU long names and links.
    files = {}
    pos = 0
    while pos + 512 <= len(data) and data[pos : pos + 512] != bytes(512):
        info = tarfile.TarInfo.frombuf(data[pos : pos + 512], "utf-8", "strict")
        name = info.name
        require(
            info.type == tarfile.REGTYPE
            and name in FILES | {MANIFEST, SIGNATURE}
            and name not in files
        )
        pos += 512
        require(0 <= info.size <= LIMIT and pos + info.size <= len(data))
        files[name] = data[pos : pos + info.size]
        pos += ((info.size + 511) // 512) * 512
    require(
        len(data) - pos >= 1024
        and not any(data[pos:])
        and files.keys() == FILES | {MANIFEST, SIGNATURE}
    )
    return files


def write(data, out, sign_key, recipient):
    files = {
        k + ".jsonl": b"".join(encode(row) + b"\n" for row in data[k]) for k in TABLES
    }
    for key in ("study", "replay"):
        files[key + ".json"] = encode(data[key])
    require(
        all(len(line) <= ROW for body in files.values() for line in body.splitlines())
    )
    header = manifest(files, data["study"], data["replay"])
    header.update(capsule=uid(), created=datetime.now(UTC).isoformat())
    with TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)
        files[MANIFEST] = encode(header)
        (folder / MANIFEST).write_bytes(files[MANIFEST])
        run("minisign", "-S", "-s", sign_key.resolve(), "-m", folder / MANIFEST)
        files[SIGNATURE] = (folder / SIGNATURE).read_bytes()
        tar = folder / "study.tar"
        tar.write_bytes(pack(files))
        run("zstd", "-q", tar)
        path = folder / "sealed"
        run("age", "-R", recipient.resolve(), "-o", path, folder / "study.tar.zst")
        path.chmod(0o600)
        os.link(path, out)
    return header["logical"]


def parse(raw):
    require(len(raw) <= ROW)
    obj = json.loads(raw, object_pairs_hook=unique_keys)
    require(type(obj) == dict and encode(obj) == raw)
    return obj


def read(path, identity, trust):
    require(path.is_file() and path.stat().st_size <= LIMIT + 2**20)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        compressed = folder / "data.zst"
        compressed.write_bytes(
            run(
                "age",
                "-d",
                "-i",
                identity.resolve(),
                path.resolve(),
                limit=LIMIT + 2**20,
            )
        )
        files = unpack(run("zstd", "-qdc", "-M64MB", compressed))
        for name in (MANIFEST, SIGNATURE):
            require(len(files[name]) <= 65536)
            (folder / name).write_bytes(files.pop(name))
        run(
            "minisign", "-V", "-H", "-q", "-p", trust.resolve(), "-m", folder / MANIFEST
        )
        raw = (folder / MANIFEST).read_bytes()
    header = parse(raw)
    capsule = header.pop("capsule")
    datetime.fromisoformat(header.pop("created"))
    study, replay = parse(files["study.json"]), parse(files["replay.json"])
    require(encode(header) == encode(manifest(files, study, replay)))
    require(sum(v["rows"] for v in header["members"].values()) <= 1000000)
    result = {"study": study, "replay": replay}
    for k in TABLES:
        body = files[k + ".jsonl"]
        require(not body or body.endswith(b"\n"))
        result[k] = []
        stream = io.BytesIO(body)
        while line := stream.readline(ROW + 1):
            require(line.endswith(b"\n"))
            result[k].append(parse(line[:-1]))
    return result, {
        "capsule": capsule,
        "manifest": sha(raw),
        "logical": header["logical"],
    }
