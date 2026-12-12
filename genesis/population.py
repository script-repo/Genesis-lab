"""Version one. Replay completed practice cases to derive each solver's policy."""

from fractions import Fraction

import sqlalchemy as sa

from .formula import FIELDS, digest, evaluate, parse, prompt

SOLVERS = {
    "solver": "Search the allowed integer coefficients systematically.",
    "linear": "Infer slope from two distinct inputs, then solve for the intercept.",
    "quadratic": "Use differences of slopes across three inputs to recover curvature.",
    "absolute": "Try each allowed vertex k and fit a line in distance from k.",
    "modulo": "Test periods k using equal outputs, then fit slope against residues.",
}
SUPPORT = {
    "director": "Balance family coverage and revisit weak results",
    "explorer": "Choose six or eight observations",
    "researcher": "Rank active examples by reuse outcomes",
    "resource_manager": "Cap examples per request",
    "meta_learner": "Compare solver success within family",
    "evolution_manager": "Adjust strategy after errors or recovery",
    "critic": "Check output schema and visible pairs",
    "verifier": "Score twelve private points",
    "archivist": "Share verified examples within the study",
}
ROLES = [*SUPPORT, *SOLVERS]
STRATEGIES = [
    "Check the result before answering.",
    "Reject candidates that fail even one visible pair.",
    "Check each candidate against all visible pairs and recheck the output schema.",
]


def propose(events):
    groups = {f: [e for e in events if e["family"] == f] for f in FIELDS}
    floor = min(map(len, groups.values()))

    def rate(rows):
        return Fraction(
            1 + sum(e["hits"] == 12 and e["review"] == "fit" for e in rows),
            2 + len(rows),
        )

    family = min(
        (f for f in groups if len(groups[f]) <= floor + 1),
        key=lambda f: (min(2, len(groups[f])), rate(groups[f]), len(groups[f])),
    )
    rows = groups[family]
    candidates = {
        role: [e for e in rows if e["lead"] == role] for role in (family, "solver")
    }
    if len(rows) < 2 or len(rows) % 5 == 4:
        lead = min(candidates, key=lambda role: len(candidates[role]))
        reason = "initial trial" if len(rows) < 2 else "exploration"
    else:
        lead = max(candidates, key=lambda role: rate(candidates[role]))
        reason = "success estimate"
    past = candidates[lead]
    stage = version = 0
    if past:
        last = past[-1]
        stage = last["stage"]
        if last["hits"] != 12 or last["review"] != "fit":
            stage = min(2, stage + 1)
        elif (
            len(past) >= 2
            and past[-2]["hits"] == 12
            and past[-2]["review"] == "fit"
            and past[-2]["stage"] == stage
        ):
            stage = max(0, stage - 1)
        version = last["version"] + int(stage != last["stage"])
    return {
        "family": family,
        "lead": lead,
        "reason": reason,
        "version": version,
        "stage": stage,
        "points": 8 if stage else 6,
        "limit": min(2, 1 + stage),
    }


def render(plan, request):
    text = prompt(request["target"], request["examples"])
    if not plan:
        return text
    return SOLVERS[plan["lead"]] + " " + STRATEGIES[plan["stage"]] + " " + text


def pin(plan, request, sources):
    return {**plan, "sources": sources, "checksum": digest(render(plan, request))}


def outcome(plan, request, response, hits):
    try:
        params = parse(response, plan["family"])
        fits = all(evaluate(params, x) == y for x, y in request["target"]["pairs"])
        review = "fit" if fits else "mismatch"
    except ValueError:
        review = "invalid"
    return {**plan, "review": review, "hits": hits}


def history(lab, db, sid):
    p, a = lab.p, lab.a
    query = (
        sa.select(p.c.delegation, p.c.request, a.c.response, a.c.hits)
        .select_from(p.join(a))
        .where(p.c.study == sid)
        .order_by(p.c.sequence)
    )
    return [outcome(*row) for row in db.execute(query)]


def inspect(lab, db, sid):
    g, j = lab.g, lab.jobs
    if not db.scalar(sa.select(j.c.population).where(j.c.study == sid)):
        return None
    events = history(lab, db, sid)
    ids = dict(db.execute(sa.select(g.c.role, g.c.id).where(g.c.study == sid)).all())
    solvers = []
    for role, method in SOLVERS.items():
        rows = [e for e in events if e["lead"] == role]
        solvers.append(
            {
                "role": role,
                "id": ids[role],
                "method": method,
                "trials": len(rows),
                "passes": sum(e["hits"] == 12 for e in rows),
                "flags": sum(e["review"] != "fit" for e in rows),
            }
        )
    return {
        "solvers": solvers,
        "support": [{"role": r, "id": ids[r], "task": t} for r, t in SUPPORT.items()],
        "events": events,
    }
