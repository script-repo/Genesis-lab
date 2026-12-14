"""Operator reports use an explicit allowlist. Never render the source snapshot."""

import hashlib
import json
import platform
import re
import shutil
import statistics
import subprocess
import time
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import psutil
import sqlalchemy as sa

from . import curriculum, envelope, transfer, workshop
from .curriculum import DOMAINS
from .formula import FIELDS
from .jobs import Profile


def fingerprint(obj):
    return envelope.sha(envelope.encode(obj))


def build():
    root = Path(__file__).parent
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.py")):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def gpu():
    if not shutil.which("nvidia-smi"):
        return None
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            timeout=2,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        used, total, driver = output.splitlines()[0].split(",")
        if re.fullmatch(r"[0-9.]+", driver.strip()):
            return int(used), int(total), driver.strip()
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return None


class Monitor:
    def __init__(self):
        self.start = time.monotonic()
        self.samples = {
            "peak_host_ram_mib": 0,
            "peak_first_gpu_mib": None,
            "gpu_capacity_mib": None,
            "driver": None,
            "samples": 0,
            "gpu_samples": 0,
        }

    def sample(self):
        d = self.samples
        ram = psutil.virtual_memory()
        d["peak_host_ram_mib"] = max(
            d["peak_host_ram_mib"], (ram.total - ram.available) // 2**20
        )
        d["samples"] += 1
        if v := gpu():
            d["peak_first_gpu_mib"] = max(d["peak_first_gpu_mib"] or 0, v[0])
            d["gpu_capacity_mib"] = v[1]
            d["driver"] = v[2]
            d["gpu_samples"] += 1
        d["monitor_seconds"] = round(time.monotonic() - self.start, 3)


def summary(lab, name, monitor=None):
    with lab.engine.connect() as db:
        sid = db.scalar(sa.select(lab.s.c.id).where(lab.s.c.name == name))
        if not sid:
            raise ValueError("Unknown study")
        job = db.execute(sa.select(lab.jobs).where(lab.jobs.c.study == sid)).first()
        origin = db.scalar(
            sa.select(lab.transfers.c.state).where(lab.transfers.c.study == sid)
        )
        ledger = db.execute(
            sa.select(lab.ledger)
            .join(lab.p, lab.p.c.id == lab.ledger.c.problem)
            .where(lab.p.c.study == sid)
        ).all()
    model = job.profile["model"] if job else None
    data = {
        "format": "genesis-report/1",
        "generated": datetime.now(UTC).isoformat(),
        "objective": "workshop-v1"
        if job and job.workshop
        else "curriculum-v1"
        if job and job.curriculum
        else "formula-v1",
        "study": sid,
        "status": job.status if job else "cli",
        "environment": {
            "package": version("genesis-lab"),
            "source_sha256": build(),
            "python": platform.python_version(),
            "os": platform.system(),
            "kernel": platform.release().split("-")[0],
            "database": lab.engine.dialect.name,
        },
        "source": "imported" if origin else "local",
        "telemetry": monitor.samples if monitor else None,
        "family_order": list(
            workshop.tools.OPS
            if job and job.workshop
            else DOMAINS
            if job and job.curriculum
            else FIELDS
        ),
        "settings": {
            k: job.profile[k]
            for k in ("calls", "cases", "tokens", "interval", "minutes")
        }
        if job and (not origin or origin["bound"])
        else None,
        "calls_used": job.calls if job else None,
        "resume_eligible": bool(
            job
            and job.status in ("paused", "blocked")
            and not job.inflight
            and (not origin or origin["bound"])
            and job.calls < job.profile["calls"]
            and (not job.deadline or job.deadline > time.time())
        ),
        "model_id_sha256": fingerprint(model) if model else None,
        "fixture": model == "offline-v1" if model else None,
        "replay": "unavailable",
        "mismatches": None,
        "audit": None,
    }
    if job and (job.status in ("queued", "running", "blocked") or job.inflight):
        return data
    try:
        snapshot = transfer.snapshot(lab, name)
    except (KeyError, IndexError, ValueError, TypeError, RuntimeError, AttributeError):
        data.update(replay="failed or unsettled", resume_eligible=False)
        return data
    study = snapshot["study"]
    state = study["evolution"]
    pop = snapshot["policies"]
    active = state["active"] if state else None
    by_family = {f: {"attempts": 0, "passes": 0} for f in data["family_order"]}
    measurements = 0
    uses = []
    for problem, attempt in zip(
        snapshot["problems"], snapshot["attempts"], strict=True
    ):
        counts = by_family[problem["case_data"]["family"]]
        counts["attempts"] += 1
        counts["passes"] += int(attempt["hits"] == 12)
        measurements += len(problem["request"]["target"]["pairs"])
        uses.append(attempt["usage"])
    practice_ms = [u.get("ms") for u in uses]
    sizes = {"practice": len(uses), "evaluation": 0, "audit": 0, "discarded": 0}
    for panel in snapshot["panels"]:
        split = (
            "discarded"
            if panel.get("discarded")
            else "audit"
            if panel["audit"]
            else "evaluation"
        )
        sizes[split] += len(panel["cases"])
        for row in panel["results"]:
            measurements += row["points"]
            uses.append(row["usage"])
    history = state["history"] if state else []
    if history and history[-1]["outcome"] == "Audit":
        audit = history[-1]
        base = audit["scores"]["0"]
        tested = audit["scores"][str(audit["parent"])]
        data["audit"] = {
            "policy": audit["parent"],
            "baseline": base["passes"],
            "tested": tested["passes"],
            "delta": tested["passes"] - base["passes"],
            # Tournament deltas are relative to the incumbent. Reverse the G0 row.
            "wins": base["losses"],
            "losses": base["wins"],
            "still_active": active == audit["parent"],
        }
    with lab.engine.connect() as db:
        plans = db.scalars(sa.select(lab.p.c.plan).where(lab.p.c.study == sid))
        denied = Counter(p["denied"] for p in plans if p and p.get("denied"))
    recovered = sum(r.result.get("hits") == 12 for r in ledger)
    warm = [x for x in practice_ms[1:] if x is not None]
    # Ignore machine-specific settings, binding and status in transport comparisons.
    data.update(
        replay="verified",
        mismatches=0,
        fixture=study["model"] == "offline-v1",
        model_id_sha256=fingerprint(study["model"]),
        evidence_sha256=fingerprint(
            {**snapshot, "study": {k: v for k, v in study.items() if k != "status"}}
        ),
        agents={g["role"]: g["id"] for g in snapshot["agents"]},
        active=active,
        parents=pop[active]["parents"] if pop else [],
        history=history,
        rollbacks=len(snapshot["events"]),
        checkpoints=len(snapshot["learners"][0]["runs"]) if snapshot["learners"] else 0,
        splits=sizes,
        practice=by_family,
        measurements=measurements,
        local_responses=len(uses),
        first_practice_ms=practice_ms[0],
        later_practice_median_ms=statistics.median(warm) if warm else None,
        tokens={
            k: sum(u[k] for u in uses)
            if all(type(u.get(k)) == int and u[k] >= 0 for u in uses)
            else None
            for k in ("prompt_tokens", "completion_tokens")
        },
        providers=None
        if origin
        else {
            "denied": dict(denied),
            "requests": len(ledger),
            "recoveries": recovered,
            "recovery_rate": recovered / len(ledger) if ledger else None,
            "held_or_used_tokens": sum(r.tokens for r in ledger),
            "cost_ceiling_micro_usd": sum(r.cost for r in ledger),
        },
    )
    if study.get("curriculum") == 2:
        rows = [
            workshop.event(p["request"], a["hits"])
            for p, a in zip(snapshot["problems"], snapshot["attempts"], strict=True)
        ]
        report = workshop.report(rows)
        data["workshop"] = {
            key: report[key] for key in ("checks", "all", "shift", "selected")
        }
        data["workshop"]["skills"] = len(report["library"])
        data["local_responses"] = report["all"]["skills"]["calls"]
    elif "curriculum" in study:
        lessons = [
            {
                **p["request"]["lesson"],
                "hits": a["hits"],
                "invalid": a["response"] == "{}",
            }
            for p, a in zip(snapshot["problems"], snapshot["attempts"], strict=True)
        ]
        data["curriculum"] = curriculum.report(lessons)["summary"]
    return data


def compare(report, path):
    reference = json.loads(path.read_text())
    report["comparison"] = (
        "matched"
        if (
            report["replay"] == reference.get("replay") == "verified"
            and reference.get("format") == report["format"]
            and reference.get("evidence_sha256") == report["evidence_sha256"]
        )
        else "mismatch"
    )


def markdown(data):
    def show(value):
        return "unknown" if value is None else str(value)

    source = (
        "Offline fixture"
        if data["fixture"]
        else "Configured model"
        if data["fixture"] is False
        else "Unknown model"
    )
    lines = [
        "# Genesis Lab trial",
        "",
        f"**{source}** · {data['status']} · {data['source']} evidence",
        "",
        f"Study `{data['study']}`",
        f"Replay {data['replay']} · Transfer {data.get('comparison', 'not compared')}",
    ]
    if data["replay"] != "verified":
        return "\n".join(
            lines + ["", "Results withheld until a settled study passes replay.", ""]
        )
    audit = data["audit"]
    if "workshop" in data:
        results = data["workshop"]
        selected = results["selected"]
        lines += [
            "",
            "Selected by visible evidence · "
            + " · ".join(
                f"{k} {v['passes']}/{v['total']}" for k, v in selected.items()
            ),
        ]
        lines += [
            "",
            f"## Workshop · {results['skills']} skill records",
            "",
            "| Method | All passes | Check passes | Changed rule | Recoveries | Regressions | Candidates | Calls | Output tokens | Model ms |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for method, v in results["all"].items():
            checks = results["checks"][method]
            changed = results["shift"][method]
            lines.append(
                f"| {method} | {v['passes']}/{v['total']} | {checks['passes']}/{checks['total']} | {changed['passes']}/{changed['total']} | {v['rescued']} | {v['lost']} | {v['tested']} | {v['calls']} | {show(v.get('completion_tokens'))} | {show(v.get('ms'))} |"
            )
    elif "curriculum" in data:
        lines += [
            "",
            "## Unaided checks by level",
            "",
            "| Subject | Level 1 | Level 2 | Level 3 | Reuse | Invalid replies |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in data["curriculum"]:
            cells = [
                f"{wins}/{n}" if n else "—" for wins, n in [*r["levels"], r["reuse"]]
            ]
            lines.append(
                "| " + " | ".join([r["domain"], *cells, str(r["invalid"])]) + " |"
            )
        lines += [
            "",
            "Reuse counts practice with a borrowed hint. Invalid replies include all cases.",
        ]
    elif audit:
        lines += [
            "",
            f"Latest paired audit · G0 {audit['baseline']}/24 · G{audit['policy']} {audit['tested']}/24 · {audit['wins']} wins, {audit['losses']} losses",
        ]
        if not audit["still_active"]:
            lines.append("The tested policy is no longer active.")
    else:
        lines += ["", "No completed final audit."]
    label = (
        "All lessons"
        if "curriculum" in data or "workshop" in data
        else "Practice family"
    )
    lines += ["", f"| {label} | Passed | Cases |", "|---|---:|---:|"]
    for f, c in data["practice"].items():
        lines.append(f"| {f} | {c['passes']} | {c['attempts']} |")
    lines += [
        "",
        f"Local responses {data['local_responses']} · Measurements {data['measurements']}  ",
        f"Input tokens {show(data['tokens']['prompt_tokens'])} · Output tokens {show(data['tokens']['completion_tokens'])}  ",
        f"First practice latency {show(data['first_practice_ms'])} ms · Later median {show(data['later_practice_median_ms'])} ms",
    ]
    if m := data["telemetry"]:
        lines += [
            "",
            f"Observed {m['monitor_seconds']} s · Peak system RAM {m['peak_host_ram_mib']} MiB · Peak GPU memory {show(m['peak_first_gpu_mib'])} MiB",
        ]
    for h in data["history"]:
        reasons = ", ".join(
            "G" + k + " " + v["reason"] for k, v in h["scores"].items() if "reason" in v
        )
        lines += [
            "",
            f"Round {h['round']} · {h['outcome']} · G{h['winner']}  ",
            reasons,
        ]
    if data["fixture"]:
        lines += [
            "",
            "Offline enumeration checks the workflow only."
            if "curriculum" in data
            else "Offline heuristic checks workflow only."
            if "workshop" in data
            else "Simulated errors and usage. This run provides no hardware performance or model improvement evidence.",
        ]
    return "\n".join(line.rstrip() for line in lines) + "\n"


def save(data, out):
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "report.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    (out / "report.md").write_text(markdown(data))
    if data["replay"] != "verified" or data.get("comparison") == "mismatch":
        raise ValueError("Report saved with incomplete or mismatching evidence")


def watch(lab, name, attach, cold_start=False):
    with lab.engine.connect() as db:
        profile = db.scalar(
            sa.select(lab.runtime.c.value).where(lab.runtime.c.key == "profile")
        )
        beat = db.scalar(
            sa.select(lab.runtime.c.value).where(lab.runtime.c.key == "heartbeat")
        )
    if cold_start and attach:
        raise ValueError("Cold start can only be declared when starting a new trial")
    if not attach:
        cfg = Profile.model_validate(profile)
        if (
            not cfg.url
            or cfg.calls < 372
            or time.time() - beat > 140
            or cfg.model not in cfg.models()
        ):
            raise ValueError("Save a live model, allow 372+ calls and start the worker")
        lab.schedule(name, 0, 3, expected=cfg)
    monitor = Monitor()
    while True:
        monitor.sample()
        with lab.engine.connect() as db:
            row = db.execute(
                sa.select(lab.jobs.c.status, lab.jobs.c.inflight)
                .join(lab.s, lab.s.c.id == lab.jobs.c.study)
                .where(lab.s.c.name == name)
            ).first()
            beat = db.scalar(
                sa.select(lab.runtime.c.value).where(lab.runtime.c.key == "heartbeat")
            )
        if not row:
            raise ValueError("No such mission")
        if (
            row.status not in ("running", "queued") and not row.inflight
        ) or time.time() - beat > 180:
            break
        time.sleep(2)
    data = summary(lab, name, monitor)
    data["telemetry"]["scope"] = "attached" if attach else "from launch"
    data["telemetry"]["cold_start_declared"] = cold_start
    data["cold_ms"] = data.get("first_practice_ms") if cold_start else None
    return data
