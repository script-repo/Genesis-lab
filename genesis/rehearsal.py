"""Run the offline acceptance rehearsal without opening the operator database."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import sqlalchemy as sa

from . import envelope, release, transfer
from .jobs import Lab, Profile
from .memory import migrate


def open_lab(path):
    engine = sa.create_engine("sqlite:///" + str(path))
    migrate(engine)
    lab = Lab(engine)
    with engine.begin() as db:
        lab.put(db, "profile", Profile(model="offline-v1", calls=500).model_dump())
    return lab


def tick(lab):
    # Skip inter-call waiting only in this isolated offline database.
    with lab.engine.begin() as db:
        db.execute(lab.jobs.update().values(due=0))
    lab.tick()


def finish(lab):
    for i in range(501):
        tick(lab)
        with lab.engine.connect() as db:
            status = db.scalar(sa.select(lab.jobs.c.status))
        if status == "completed":
            return
        if status != "running":
            break
    raise RuntimeError("Fixture did not complete")


def keys(root):
    def run(*args):
        return subprocess.check_output(args, stderr=subprocess.DEVNULL)

    run("age-keygen", "-o", root / "identity")
    (root / "recipient").write_bytes(run("age-keygen", "-y", root / "identity"))
    run("minisign", "-GW", "-s", root / "sign", "-p", root / "trust")


def copy_study(lab, root, folder):
    data = transfer.snapshot(lab, "fixture")
    source = release.summary(lab, "fixture")
    release.save(source, folder / "source")
    file = root / (folder.name + ".genesis")
    envelope.write(data, file, root / "sign", root / "recipient")
    destination = open_lab(root / (folder.name + ".sqlite"))
    args = destination, file, root / "identity", root / "trust"
    envelope.require(transfer.restore(*args, True)["result"] == "verified")
    envelope.require(transfer.restore(*args, False)["result"] == "imported")
    envelope.require(transfer.restore(*args, False)["result"] == "already imported")
    restored = release.summary(destination, "fixture")
    release.compare(restored, folder / "source/report.json")
    release.save(restored, folder / "restored")
    return destination


def rehearse(root, out):
    keys(root)
    path = root / "lab.sqlite"
    lab = open_lab(path)
    sid = lab.schedule("fixture", 0, 3)
    with lab.engine.begin() as db:
        db.execute(lab.s.update().values(seed=bytes(32)))
    for _ in range(13):
        tick(lab)
    lab.control(sid, "pause")
    before = lab.evo.inspect(sid)
    recent = lab.recall("fixture", "linear")
    lab.engine.dispose()
    lab = open_lab(path)
    tick(lab)
    envelope.require(
        before == lab.evo.inspect(sid) and recent == lab.recall("fixture", "linear")
    )
    with lab.engine.connect() as db:
        envelope.require(db.scalar(sa.select(lab.jobs.c.calls)) == 13)
    lab.control(sid, "resume")
    finish(lab)
    state = lab.evo.inspect(sid)
    envelope.require(state["phase"] == "complete" and state["round"] == 3)
    restored = copy_study(lab, root, out / "original")
    active = state["active"]
    if active:
        lab.evo.rollback(sid, 0)
        after = copy_study(lab, root, out / "rollback")
        after.engine.dispose()
    transfer.bind(restored, "fixture")
    restored.evo.extend(sid)
    finish(restored)
    continuation = release.summary(restored, "fixture")
    release.save(continuation, out / "continued")
    envelope.require(continuation["splits"]["practice"] == 48)
    restored.engine.dispose()
    lab.engine.dispose()
    return {
        "simulation": True,
        "database_reopened": True,
        "paused_calls": 13,
        "rollback_checked": bool(active),
        "restored_rounds": 4,
        "replay": continuation["replay"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with TemporaryDirectory() as directory:
        result = rehearse(Path(directory), args.out)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
