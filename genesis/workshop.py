"""Tool-assisted course. Only public evidence reaches the search process."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import sqlalchemy as sa

from . import bench_tools as tools
from .formula import canonical, digest, unique_keys

PREFIX = "Genesis workshop v1\n"
REVISION = "\nRevise this candidate using the public counterexample or format error: "


def steps(target, raw):
    try:
        if type(raw) != str or len(raw.encode()) > 1024:
            return []
        obj = json.loads(raw, object_pairs_hook=unique_keys)
        if type(obj) != dict or set(obj) != {"steps"}:
            return []
        seq = obj["steps"]
        if (
            type(seq) != list
            or len(seq) != target["level"] + 2
            or any(type(s) != str or s not in tools.OPS[target["family"]] for s in seq)
            or len(set(seq)) != len(seq)
        ):
            return []
        return seq
    except (ValueError, RecursionError):
        return []


def score(case, raw):
    seq = steps(case["target"], raw)
    return ({"steps": seq}, tools.grade(case["hidden"], seq)[0]) if seq else (None, 0)


def plan(events):
    domain = list(tools.OPS)[len(events) % 2]
    rows = [r for r in events if r["domain"] == domain]
    level = rows[-1]["level"] if rows else 1
    if rows and rows[-1]["check"]:
        if rows[-1]["hits"] < 12:
            level = max(1, level - 1)
        elif sum(r["hits"] == 12 for r in rows[-4:-1]) >= 2:
            level = min(3, level + 1)
    return {
        "domain": domain,
        "level": level,
        "check": len(rows) % 4 == 3,
        "shift": len(rows) % 8 == 7,
    }


def draw(token, lesson):
    if type(token) != str or not re.fullmatch("[a-f0-9]{64}", token):
        raise ValueError("Invalid token")
    domain = lesson["domain"]
    # A study-specific motif recurs on fresh inputs with different suffixes.
    ops = list(tools.OPS[domain])
    seq = []
    for i in range(lesson["level"] + 2):
        index = int(token[4 * i : 4 * i + 4], 16)
        if i == 0 and lesson.get("shift"):
            index += 1
        seq.append(ops.pop(index % len(ops)))
    pairs = []
    for index in range(64):
        b = bytes.fromhex(digest([token, index]))
        x = (
            [v % 19 - 9 for v in b[:5]]
            if domain == "signals"
            else [v % 10 for v in b[:9]]
        )
        if any(old == x for old, _ in pairs):
            continue
        pairs.append([x, tools.run(x, seq)])
        if len(pairs) == 18:
            break
    if len(pairs) != 18:
        raise ValueError("Insufficient samples")
    return {
        "family": domain,
        "function_hash": token,
        "target": {"family": domain, "pairs": pairs[:6], "level": lesson["level"]},
        "hidden": pairs[6:],
    }


def library(events):
    records = {}
    latest = {}
    versions = {}
    for i, e in enumerate(events, 1):
        if e["check"]:
            continue
        best = e["arms"][e["chosen"]]["trace"][-1]
        if e["hits"] != 12 or best["matches"] != 6:
            continue
        for n in (2, len(best["steps"])):
            seq = best["steps"][:n]
            key = digest([e["domain"], seq])[:16]
            family = (e["domain"], tuple(seq[:2]), len(seq))
            if key not in records:
                versions[family] = versions.get(family, 0) + 1
            r = records.setdefault(
                key,
                {
                    "id": key,
                    "domain": e["domain"],
                    "steps": seq,
                    "version": versions[family],
                    "parent": latest.get(family),
                    "passes": 0,
                    "first": i,
                },
            )
            if not r["passes"]:
                latest[family] = key
            r.update(passes=r["passes"] + 1, last=i)
    return sorted(records.values(), key=lambda s: (-s["passes"], -s["last"], s["id"]))


def select(events, lesson):
    return [
        s
        for s in library(events)
        if s["domain"] == lesson["domain"] and len(s["steps"]) <= lesson["level"] + 2
    ][:12]


def render(req):
    t = req["target"]
    intro = (
        PREFIX
        + f'Infer exactly {t["level"] + 2} distinct operations in order from input/output pairs. Return only {{"steps":["name",...]}}. Grids are flat row-major 3x3 digits. Allowed operations '
        + canonical(tools.OPS[t["family"]])
    )
    if req.get("feedback"):
        intro += REVISION + canonical(req["feedback"])
    return intro + "\n" + canonical(t)


def offline(text):
    # A deliberately shallow public search as the fixture model.
    t = json.loads(text.splitlines()[-1])
    ops = list(tools.OPS[t["family"]])
    if REVISION in text:
        signal = json.loads(text.split(REVISION, 1)[1].splitlines()[0])
        if "input" in signal:
            # Prioritize the failing pair in the second greedy proposal.
            t["pairs"] = [[signal["input"], signal["expected"]]]
    seq = []
    for _ in range(t["level"] + 2):
        seq.append(
            max(
                (s for s in ops if s not in seq),
                key=lambda s: tools.grade(t["pairs"], [*seq, s]),
            )
        )
    return canonical({"steps": seq})


def isolated(target, drafts, skills):
    payload = {"target": target, "drafts": drafts, "skills": skills}
    try:
        out = subprocess.run(
            [sys.executable, "-I", "-S", str(Path(tools.__file__).resolve())],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            env={},
            cwd="/",
            timeout=4,
            check=True,
        )
        return json.loads(out.stdout)
    except subprocess.SubprocessError as exc:
        raise RuntimeError("Workshop tool failed") from exc


def feedback(target, arm):
    best = arm["trace"][-1]
    seq = best["steps"]
    if not seq:
        return {"error": "invalid operations or format"}
    for x, y in target["pairs"]:
        value = tools.run(x, seq)
        if value != y:
            return {"steps": seq, "input": x, "got": value, "expected": y}
    return None


def history(lab, db, sid):
    p, a = lab.p, lab.a
    rows = db.execute(
        sa.select(p.c.request, a.c.hits)
        .select_from(p.join(a))
        .where(p.c.study == sid)
        .order_by(p.c.sequence)
    )
    return [event(req, hits) for req, hits in rows]


def event(req, hits):
    return {
        **req["lesson"],
        "hits": hits,
        "arms": req["arms"],
        "chosen": req["chosen"],
        "calls": len(req["drafts"]),
        "drafts": req["drafts"],
        "feedback": req.get("feedback"),
        "first_search": req.get("first_search"),
    }


def lesson(lab, db, study, model, pending, uid):
    events = history(lab, db, study.id)
    assignment = plan(events)
    first = db.scalar(
        sa.select(lab.p.c.fingerprint)
        .where(lab.p.c.study == study.id, lab.p.c.family == assignment["domain"])
        .order_by(lab.p.c.sequence)
        .limit(1)
    )
    recurring = (first or digest(["motif", study.seed.hex(), assignment["domain"]]))[:8]
    token = (
        pending.fingerprint
        if pending
        else recurring + digest(["workshop", study.seed.hex(), len(events)])[8:]
    )
    case = draw(token, assignment)
    req = {"target": case["target"], "lesson": assignment, "drafts": []}
    if pending:
        old = pending.request
        if old["drafts"]:
            req = revise(req, old["drafts"][0], select(events, assignment))
        if req != old or pending.case_data != case:
            raise ValueError("Workshop changed")
        return pending.id, render(req)
    key = uid()
    db.execute(
        lab.p.insert().values(
            id=key,
            study=study.id,
            sequence=len(events),
            split="curriculum",
            family=case["family"],
            fingerprint=token,
            case_data=case,
            request=req,
            source_ids=[],
            model_id=model,
        )
    )
    return key, render(req)


def revise(req, draft, skills):
    first = tools.compare(req["target"], [draft["steps"]], skills)
    signal = feedback(req["target"], first["search"])
    if signal is None:
        raise ValueError("Unnecessary revision")
    return {**req, "drafts": [draft], "feedback": signal, "first_search": first}


def combine(drafts):
    return {
        k: sum(d["usage"][k] for d in drafts)
        for k in ("prompt_tokens", "completion_tokens", "ms")
        if all(k in d["usage"] for d in drafts)
    }


def finalize(case, req, drafts, arms):
    # Every arm has committed its answer before private evaluation begins.
    if "first_search" in req:
        for name in ("search", "skills"):
            prev = req["first_search"][name]
            arm = arms[name]
            if tools.grade(
                req["target"]["pairs"], prev["trace"][-1]["steps"]
            ) > tools.grade(req["target"]["pairs"], arm["trace"][-1]["steps"]):
                arm["trace"].append({**prev["trace"][-1], "source": "retained"})
            arm["tested"] += prev["tested"]
    # Select using public examples only. Prefer the simpler method on ties.
    chosen = max(
        tools.ARMS,
        key=lambda name: tools.grade(
            req["target"]["pairs"], arms[name]["trace"][-1]["steps"]
        ),
    )
    seq = arms[chosen]["trace"][-1]["steps"]
    for arm in arms.values():
        arm["hits"] = tools.grade(case["hidden"], arm["trace"][-1]["steps"])[0]
    return (
        {**req, "drafts": drafts, "arms": arms, "chosen": chosen},
        canonical({"steps": seq} if seq else {}),
        combine(drafts),
    )


def record(lab, db, row, raw, usage):
    req = row.request
    target = req["target"]
    drafts = [*req["drafts"], {"steps": steps(target, raw), "usage": usage}]
    skills = select(history(lab, db, row.study), req["lesson"])
    arms = isolated(target, [d["steps"] for d in drafts], skills)
    j = lab.s.metadata.tables["missions"]
    job = db.execute(sa.select(j).where(j.c.study == row.study)).one()
    spare = job.profile["calls"] - job.calls > job.profile["cases"] - row.sequence - 1
    if (
        len(drafts) == 1
        and spare
        and job.deadline
        and time.time() + job.profile["interval"] + 1 < job.deadline
        and (signal := feedback(target, arms["search"]))
    ):
        data = {**req, "drafts": drafts, "feedback": signal, "first_search": arms}
        result = None
    else:
        data, answer, totals = finalize(row.case_data, req, drafts, arms)
        result = answer, totals
    db.execute(lab.p.update().where(lab.p.c.id == row.id).values(request=data))
    return result


def validate(p, a, events):
    req = p["request"]
    lesson_data = plan(events)
    case = draw(p["case_data"]["function_hash"], lesson_data)
    initial = {"target": case["target"], "lesson": lesson_data, "drafts": []}
    skills = select(events, lesson_data)
    drafts = req["drafts"]
    if type(drafts) != list or len(drafts) not in (1, 2):
        raise ValueError("Invalid attempts")
    for d in drafts:
        u = d["usage"]
        if (
            set(d) != {"steps", "usage"}
            or type(u) != dict
            or not u.keys() <= {"ms", "prompt_tokens", "completion_tokens"}
            or any(type(v) != int or not 0 <= v <= 10**10 for v in u.values())
            or d["steps"] != steps(case["target"], canonical({"steps": d["steps"]}))
        ):
            raise ValueError("Bad draft")
    if len(drafts) == 2:
        initial = revise(initial, drafts[0], skills)
    arms = tools.compare(case["target"], [d["steps"] for d in drafts], skills)
    expected, answer, usage = finalize(case, initial, drafts, arms)
    if canonical(
        [case, expected, answer, usage, arms[expected["chosen"]]["hits"]]
    ) != canonical([p["case_data"], req, a["response"], a["usage"], a["hits"]]):
        raise ValueError("Workshop replay mismatch")
    events.append(event(req, a["hits"]))


def report(events):
    def cost(rows, name):
        used = [
            d
            for e in rows
            for d in e["drafts"][: 1 if name in ("direct", "fixed") else 2]
        ]
        return {"calls": len(used), **combine(used)}

    def stats(rows):
        return {
            name: {
                **cost(rows, name),
                "passes": sum(e["arms"][name]["hits"] == 12 for e in rows),
                "tested": sum(e["arms"][name]["tested"] for e in rows),
                "total": len(rows),
                "rescued": sum(
                    e["arms"]["direct"]["hits"] != 12 and e["arms"][name]["hits"] == 12
                    for e in rows
                ),
                "lost": sum(
                    e["arms"]["direct"]["hits"] == 12 and e["arms"][name]["hits"] != 12
                    for e in rows
                ),
            }
            for name in tools.ARMS
        }

    return {
        "selected": {
            k: {"passes": sum(e["hits"] == 12 for e in rows), "total": len(rows)}
            for k, rows in (
                ("all", events),
                ("checks", [e for e in events if e["check"]]),
                ("shift", [e for e in events if e["shift"]]),
            )
        },
        "all": stats(events),
        "checks": stats([e for e in events if e["check"]]),
        "shift": stats([e for e in events if e["shift"]]),
        "library": library(events),
        "events": events,
        "next": plan(events),
    }
