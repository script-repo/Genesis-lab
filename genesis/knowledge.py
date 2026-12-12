"""Rebuild study-local memory from ordered practice evidence, independent of wall time."""

from collections import defaultdict

import sqlalchemy as sa

from .formula import DOMAIN, FIELDS, canonical, digest, evaluate, parse

HALF_LIFE = 32


def evidence(lab, db, sid, family=None):
    p, a, e, r = lab.p, lab.a, lab.e, lab.r
    q = (
        sa.select(
            p.c.sequence,
            p.c.family,
            p.c.request,
            p.c.source_ids,
            a.c.id.label("attempt"),
            a.c.hits,
            a.c.response,
            e.c.id,
            e.c.source,
            e.c.content,
            e.c.checksum,
            e.c.archived,
            r.c.id.label("revoked"),
        )
        .select_from(p.join(a).outerjoin(e).outerjoin(r))
        .where(p.c.study == sid, p.c.split == "practice")
        .order_by(p.c.sequence)
    )
    if family:
        q = q.where(p.c.family == family)
    return db.execute(q).all()


def consistent(content, checksum, target, response):
    try:
        solution = parse(response, target["family"])
        return (
            checksum == digest(content)
            and canonical(content) == canonical({**target, "solution": solution})
            and all(evaluate(solution, x) == y for x, y in target["pairs"])
        )
    except (TypeError, ValueError, KeyError, IndexError):
        return False


def classify(rows):
    """Two different predictions for exactly the same evidence are ambiguous."""
    states = {}
    observations = defaultdict(dict)
    signatures = {}
    for row in rows:
        if not row.id:
            continue
        if row.revoked:
            states[row.id] = "revoked"
        elif row.archived:
            states[row.id] = "archived"
        elif row.hits != 12 or not consistent(
            row.content, row.checksum, row.request["target"], row.response
        ):
            states[row.id] = "conflict"
        else:
            signature = digest([evaluate(row.content["solution"], x) for x in DOMAIN])
            key = digest([row.family, sorted(row.content["pairs"])])
            observations[key][row.id] = signature
    for group in observations.values():
        if len(set(group.values())) > 1:
            states.update(dict.fromkeys(group, "conflict"))
        else:
            signatures.update(group)
    seen = set()
    for row in reversed(rows):
        if row.id in signatures:
            key = (row.family, signatures[row.id])
            states[row.id] = "duplicate" if key in seen else "active"
            seen.add(key)
    return states


def scores(rows):
    """Reuse yield is a ranking signal, never a probability of mathematical truth."""
    uses = defaultdict(list)
    for index, r in enumerate(rows):
        for ref in r.source_ids:
            uses[ref].append((index, int(r.hits == 12)))
    result = {}
    for index, row in enumerate(rows):
        if not row.id:
            continue
        history = uses[row.id]
        last = history[-1][0] if history else index
        age = len(rows) - 1 - last
        confidence = (1 + sum(y for _, y in history)) / (2 + len(history))
        result[row.id] = {
            "uses": len(history),
            "age": age,
            "confidence": round(confidence, 6),
            "priority": round(confidence * 2 ** (-age / HALF_LIFE), 6),
        }
    return result


def consolidate(rows):
    states = classify(rows)
    facts = []
    methods = []
    families = {}
    for family in FIELDS:
        group = [r for r in rows if r.family == family]
        ranking = scores(group)
        strategies = defaultdict(list)
        for r in group:
            strategies[(len(r.request["target"]["pairs"]), len(r.source_ids))].append(
                r.hits == 12
            )
            if not r.id or states[r.id] == "revoked":
                continue
            fact = {
                "id": r.id,
                "family": family,
                "case": r.sequence + 1,
                "state": states[r.id],
                **ranking[r.id],
            }
            if fact["state"] == "active":
                fact["solution"] = r.content["solution"]
            facts.append(fact)
        for (points, count), outcomes in sorted(strategies.items()):
            methods.append(
                {
                    "family": family,
                    "points": points,
                    "examples": count,
                    "trials": len(outcomes),
                    "passes": sum(outcomes),
                    "confidence": round((1 + sum(outcomes)) / (2 + len(outcomes)), 6),
                }
            )
        families[family] = {
            "trials": len(group),
            "passes": sum(r.hits == 12 for r in group),
        }
    return {
        "episodes": [
            {
                "case": r.sequence + 1,
                "family": r.family,
                "hits": r.hits,
                "points": len(r.request["target"]["pairs"]),
                "examples": len(r.source_ids),
            }
            for r in reversed(rows[-10:])
        ],
        "facts": sorted(facts, key=lambda x: -x["case"]),
        "methods": methods,
        "families": families,
    }


def checkpoint(data, archived):
    # The signed capsule already carries the evidence. No derived cache is trusted.
    return {
        "version": 1,
        "archived": sorted(archived),
        "digest": digest(
            [
                1,
                sorted(archived),
                [
                    [
                        p["id"],
                        p["source_ids"],
                        p["request"]["target"],
                        a["id"],
                        a["hits"],
                    ]
                    for p, a in zip(data["problems"], data["attempts"], strict=True)
                ],
                sorted([m["id"], m["checksum"]] for m in data["memories"]),
            ]
        ),
    }


def unlocked(lab, db, sid):
    t = lab.s.metadata.tables
    if db.scalar(
        sa.select(t["evolution"].c.study).where(t["evolution"].c.study == sid)
    ):
        return False
    job = db.execute(
        sa.select(t["missions"]).where(t["missions"].c.study == sid)
    ).first()
    if job and (job.inflight or job.status in ("queued", "running")):
        return False
    return not db.scalar(
        sa.select(lab.p.c.id)
        .outerjoin(lab.a)
        .where(lab.p.c.study == sid, lab.a.c.id.is_(None))
        .limit(1)
    )


def inspect(lab, db, sid):
    if not db.scalar(sa.select(lab.s.c.id).where(lab.s.c.id == sid)):
        raise ValueError("Unknown study")
    state = consolidate(evidence(lab, db, sid))
    state["editable"] = unlocked(lab, db, sid)
    return state


def archive(lab, db, sid, example, archived):
    # Serialize through the same study row used by prepare, finish and revoke.
    db.execute(lab.s.update().where(lab.s.c.id == sid).values(name=lab.s.c.name))
    if not unlocked(lab, db, sid):
        raise ValueError("Pause between practice cases. Evolution evidence is frozen.")
    rows = evidence(lab, db, sid)
    state = classify(rows).get(example)
    if state not in ("active", "duplicate", "archived", "conflict"):
        raise ValueError("Unknown or revoked memory")
    db.execute(lab.e.update().where(lab.e.c.id == example).values(archived=archived))
