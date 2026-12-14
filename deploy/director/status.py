"""Optional, read-only Genesis Director snapshot. Python 3.11+, no dependencies."""

import json
import os
import sys
import tempfile
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from uuid import UUID

LIMIT = 16 * 1024 * 1024
STATES = {
    "queued",
    "running",
    "paused",
    "blocked",
    "completed",
    "cancelled",
    "exhausted",
}


def fetch(path):
    # Direct loopback connection. No proxies, redirects, cookies or write methods.
    conn = HTTPConnection("127.0.0.1", 8080, timeout=5)
    try:
        conn.request("GET", path)
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError("unavailable")
        body = reply.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise ValueError("oversize")
        return json.loads(body)
    finally:
        conn.close()


def count(n):
    if type(n) is not int or n < 0:
        raise ValueError("invalid counter")
    return n


def summarize(job):
    sid = str(UUID(job["study"]))
    status = job["status"]
    if status not in STATES:
        raise ValueError("unknown state")
    mode = (
        "workshop"
        if job.get("workshop")
        else "course"
        if job.get("curriculum")
        else "population"
        if job.get("population")
        else "other"
    )
    info = {
        "study": sid,
        "state": status,
        "mode": mode,
        "offline": job["profile"]["model"] == "offline-v1",
        "calls_used": count(job["calls"]),
        "call_limit": count(job["profile"]["calls"]),
        "in_flight": bool(job.get("inflight")),
    }
    if mode == "workshop":
        try:
            report = fetch("/api/curriculum/" + sid)
            scores = {}
            for group in ("all", "checks", "shift"):
                row = report["selected"][group]
                scores[group] = [count(row["passes"]), count(row["total"])]
            info["selected_passes_attempts"] = scores
        except (OSError, ValueError, KeyError, TypeError):
            info["scores_unavailable"] = True
    return info


def snapshot():
    result = {
        "schema": 1,
        "observed_utc": datetime.now(UTC).isoformat(),
        "available": False,
    }
    try:
        health = fetch("/health")
        jobs = fetch("/api/state")["jobs"]
        records = [summarize(job) for job in jobs[:10]]
        result.update(
            available=True,
            worker_online=health["worker"] == "online",
            database_online=health["database"] == "online",
            omitted=len(jobs) - len(records),
            missions=records,
        )
    except (
        OSError,
        HTTPException,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        # Never publish exception strings, raw payloads or stale records.
        return result
    return result


def live():
    data = snapshot()
    if not data["available"]:
        return data
    try:
        resources = fetch("/api/resources")
        metrics = {}
        for key in ("cpu", "ram", "gb", "free"):
            value = resources[key]
            if type(value) not in (int, float) or not 0 <= value <= (
                100 if key in ("cpu", "ram") else 10**9
            ):
                raise ValueError("invalid reading")
            metrics[
                {
                    "cpu": "cpu_percent",
                    "ram": "ram_percent",
                    "gb": "ram_gib",
                    "free": "app_free_gib",
                }[key]
            ] = value
        gpu = resources["gpu"]
        if gpu is not None:
            used, total, utilization, temperature = [count(v) for v in gpu]
            metrics["gpu"] = {
                "used_mib": used,
                "total_mib": total,
                "utilization_percent": utilization,
                "temperature_c": temperature,
            }
        else:
            metrics["gpu"] = None
        data["resources"] = metrics
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError):
        data["resources"] = None
    return data


def main():
    if sys.argv[1:] == ["--live"]:
        print(json.dumps(live(), allow_nan=False))
        return
    if len(sys.argv) != 1:
        raise SystemExit("Usage: status.py [--live]")
    folder = Path.home() / ".local/state/genesis-director"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = snapshot()
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as tmp:
        json.dump(data, tmp, indent=2, allow_nan=False)
        tmp.write("\n")
    os.replace(tmp.name, folder / "status.json")
    print("Snapshot saved" if data["available"] else "Snapshot saved · lab unavailable")


if __name__ == "__main__":
    main()
