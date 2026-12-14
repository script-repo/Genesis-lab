"""Curriculum v1. The policy sees scores only. The solver sees public pairs only."""

import json
import re
from itertools import permutations

import sqlalchemy as sa

from . import workshop
from .formula import canonical, digest, unique_keys

DOMAINS = {
    "numbers": {
        "double": "multiply by two",
        "plus3": "add three",
        "negate": "change sign",
        "square": "square the value",
    },
    "words": {
        "reverse": "reverse letters",
        "left": "move first letter to end",
        "next": "advance each letter by one, z wraps to a",
        "repeat": "append a copy of the first letter",
    },
    "lists": {
        "reverse": "reverse order",
        "left": "move first item to end",
        "plus3": "add three to each item",
        "repeat": "append a copy of the first item",
    },
}
HINTS = {
    "forward": "Simulate candidates from the input, discarding any that fail a pair.",
    "backward": "Consider the last operation first, then verify the whole sequence on every pair.",
    "invariants": "Compare lengths, signs or repeated values before trying operation orders.",
}
PREFIX = "Genesis lessons v1\n"


def apply(x, steps):
    for op in steps:
        match op:
            case "double":
                x *= 2
            case "plus3":
                x = [v + 3 for v in x] if isinstance(x, list) else x + 3
            case "negate":
                x = -x
            case "square":
                x *= x
            case "reverse":
                x = x[::-1]
            case "left":
                x = x[1:] + x[:1]
            case "next":
                x = "".join(chr((ord(c) - 96) % 26 + 97) for c in x)
            case "repeat":
                x = x + x[:1]
            case _:
                raise ValueError("Unknown operation")
    return x


def solutions(target):
    for steps in permutations(DOMAINS[target["family"]], target["level"]):
        if all(apply(x, steps) == y for x, y in target["pairs"]):
            yield list(steps)


def draw(token, domain, level):
    # Reject ambiguous visible sets so a valid interpretation always passes.
    if not re.fullmatch("[0-9a-f]{64}", token):
        raise ValueError("Invalid lesson token")
    rules = list(permutations(DOMAINS[domain], level))
    truth = rules[int(token, 16) % len(rules)]
    for retry in range(32):
        values = []
        for index in range(64):
            b = bytes.fromhex(digest([token, retry, index]))
            if domain == "numbers":
                x = b[0] % 81 - 40
            else:
                chunk = b[1 : 5 + b[0] % 4]
                x = (
                    "".join(chr(97 + c % 26) for c in chunk)
                    if domain == "words"
                    else [c % 10 for c in chunk]
                )
            if x not in values:
                values.append(x)
            if len(values) == 18:
                break
        if len(values) != 18:
            continue
        pairs = [[x, apply(x, truth)] for x in values]
        target = {"family": domain, "level": level, "pairs": pairs[:6]}
        if all(all(apply(x, s) == y for x, y in pairs[6:]) for s in solutions(target)):
            return {
                "family": domain,
                "function_hash": token,
                "target": target,
                "hidden": pairs[6:],
            }
    raise ValueError("Ambiguous lesson")


def score(case, raw):
    if case["family"] in workshop.tools.OPS:
        return workshop.score(case, raw)
    steps = answer(case["target"], raw)
    if not steps:
        return None, 0
    return {"steps": steps}, sum(apply(x, steps) == y for x, y in case["hidden"])


def answer(t, raw):
    try:
        obj = json.loads(raw, object_pairs_hook=unique_keys)
        if type(obj) != dict or set(obj) != {"steps"} or type(obj["steps"]) != list:
            return None
        steps = obj["steps"]
        if (
            len(steps) != t["level"]
            or any(type(s) != str or s not in DOMAINS[t["family"]] for s in steps)
            or len(set(steps)) != len(steps)
        ):
            return None
    except (ValueError, RecursionError):
        return None
    return steps


def plan(events):
    domain = list(DOMAINS)[len(events) % len(DOMAINS)]
    rows = [e for e in events if e["domain"] == domain]
    last = rows[-1] if rows else None
    level = last["level"] if last else 1
    if last and last["check"]:
        if last["hits"] < 12:
            level = max(1, level - 1)
        elif sum(e["hits"] == 12 for e in rows[-4:-1]) >= 2:
            level = min(3, level + 1)
    slot = len(rows) % 4
    strategy = source = None
    if slot != 3:
        strategy = list(HINTS)[(len(rows) // 4 + slot) % len(HINTS)]
        if slot == 1:
            # Reuse only a method, never a source task or solver-generated text.
            wins = [
                (i, e)
                for i, e in enumerate(events, 1)
                if e["domain"] != domain and e["hits"] == 12 and not e["check"]
            ]
            if wins:
                source, donor = max(wins, key=lambda pair: (pair[1]["level"], pair[0]))
                strategy = donor["strategy"]
    return {
        "domain": domain,
        "level": level,
        "check": slot == 3,
        "strategy": strategy,
        "source": source,
    }


def render(request):
    t = request["target"]
    method = request["lesson"]["strategy"]
    return (
        PREFIX
        + "Find the ordered operations mapping each input to its output. Use exactly "
        + str(t["level"])
        + ' distinct operations. Return only a JSON object with key "steps" and an array of operation names. Allowed operations '
        + canonical(DOMAINS[t["family"]])
        + "\n"
        + (HINTS[method] + "\n" if method else "")
        + canonical(t)
    )


def offline(text):
    return canonical({"steps": next(solutions(json.loads(text.splitlines()[-1])))})


def history(lab, db, sid):
    p, a = lab.p, lab.a
    rows = db.execute(
        sa.select(p.c.request, a.c.hits, a.c.response)
        .select_from(p.join(a))
        .where(p.c.study == sid)
        .order_by(p.c.sequence)
    )
    return [
        {**req["lesson"], "hits": hits, "invalid": answer(req["target"], raw) is None}
        for req, hits, raw in rows
    ]


def lesson(lab, db, study, model, pending, uid):
    events = history(lab, db, study.id)
    assignment = plan(events)
    token = (
        pending.fingerprint
        if pending
        else digest(["lesson-v1", study.seed.hex(), len(events)])
    )
    case = draw(token, assignment["domain"], assignment["level"])
    req = {"target": case["target"], "lesson": assignment}
    if pending:
        if pending.request != req or pending.case_data != case:
            raise ValueError("Changed pending lesson")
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


def report(events):
    summary = []
    for d in DOMAINS:
        rows = [e for e in events if e["domain"] == d]

        def tally(subset):
            return [sum(e["hits"] == 12 for e in subset), len(subset)]

        summary.append(
            {
                "domain": d,
                "invalid": sum(r.get("invalid", False) for r in rows),
                "levels": [
                    tally([r for r in rows if r["check"] and r["level"] == level])
                    for level in range(1, 4)
                ],
                "level": rows[-1]["level"] if rows else 1,
                "practice": tally([r for r in rows if not r["check"]]),
                "checks": tally([r for r in rows if r["check"]]),
                "reuse": tally([r for r in rows if r["source"]]),
            }
        )
    return {"summary": summary, "events": events, "next": plan(events)}
