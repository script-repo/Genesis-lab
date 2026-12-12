"""Small CPU MLP. The label is local primary success, never a teacher response."""

import math
import random

import sqlalchemy as sa

from .formula import FIELDS, digest

FIRST = 48
STEP = 32
TEST = 16


def initial():
    return {
        "version": 1,
        "active": 0,
        "enabled": True,
        "count": 0,
        "runs": [],
        "events": [],
    }


def features(target):
    pairs = target["pairs"]
    ys = [abs(y) for _, y in pairs]
    return [int(target["family"] == f) for f in FIELDS] + [
        int(len(pairs) == 8),
        len(set(ys)) / len(ys),
        math.log1p(max(ys)) / 10,
        sum(x < 0 for x, _ in pairs) / len(pairs),
        sum(y < 0 for _, y in pairs) / len(pairs),
        1,
    ]


def forward(net, x):
    h = [math.tanh(math.sumprod(row, x)) for row in net["hidden"]] + [1]
    return h, 1 / (1 + math.exp(-math.sumprod(net["out"], h)))


def fit(samples):
    rng = random.Random(610)

    def weights(n):
        return [rng.uniform(-0.3, 0.3) for _ in range(n)]

    net = {"hidden": [weights(10) for _ in range(6)], "out": weights(7)}
    batch = list(samples)
    for epoch in range(24):
        rng.shuffle(batch)
        for x, y, _ in batch:
            h, p = forward(net, x)
            # Sigmoid cross-entropy gradient, with a decaying step size.
            delta = (p - y) * 0.08 / (1 + epoch / 8)
            for i, row in enumerate(net["hidden"]):
                grad = delta * net["out"][i] * (1 - h[i] ** 2)
                for j, v in enumerate(x):
                    row[j] -= grad * v
            for i, v in enumerate(h):
                net["out"][i] -= delta * v
    return net


def predict(net, target):
    return forward(net, features(target))[1]


def train(state, samples):
    assess(state, samples, fit(samples[:-TEST]))


def assess(state, samples, net):
    train_set, test = samples[:-TEST], samples[-TEST:]
    parent = state["active"]
    old = state["runs"][parent - 1]["weights"] if parent else None

    def losses(model):
        return [
            ((forward(model, x)[1] if model else rule) - y) ** 2 for x, y, rule in test
        ]

    def mean(items):
        return sum(items) / len(items)

    scores, reference, current = losses(net), losses(None), losses(old)
    accepted = mean(scores) + 0.01 <= min(mean(reference), mean(current))
    for f in range(4):
        group = [i for i, (x, _, _) in enumerate(test) if x[f]]
        if group and mean([scores[i] - current[i] for i in group]) > 0.05:
            accepted = False
    number = len(state["runs"]) + 1
    run = {
        "number": number,
        "parent": parent,
        "trained": len(train_set),
        "tested": TEST,
        "brier": mean(scores),
        "rule": mean(reference),
        "incumbent": mean(current),
        "accepted": accepted,
        "weights": net,
        "checksum": digest(net),
        "evidence": digest(samples),
    }
    state["runs"].append(run)
    if accepted:
        state["active"] = number


def revoked(lab, db, sid):
    return db.scalar(
        sa.select(lab.r.c.id)
        .select_from(lab.p.join(lab.a).join(lab.e).join(lab.r))
        .where(lab.p.c.study == sid)
        .limit(1)
    )


def read(lab, db, sid):
    return db.scalar(sa.select(lab.learners.c.state).where(lab.learners.c.study == sid))


def imported(lab, db, sid):
    return db.scalar(
        sa.select(lab.transfers.c.state).where(lab.transfers.c.study == sid)
    )


def archived(lab, db, sid):
    origin = imported(lab, db, sid)
    return bool(origin and (not origin.get("training") or origin.get("validate_after")))


def forecast(lab, db, sid, target):
    state = read(lab, db, sid)
    if not state or not state["active"] or revoked(lab, db, sid):
        return None
    if archived(lab, db, sid):
        return None
    run = state["runs"][state["active"] - 1]
    if not run["accepted"] or digest(run["weights"]) != run["checksum"]:
        raise RuntimeError("Invalid neural checkpoint")
    return {"number": run["number"], "probability": predict(run["weights"], target)}


def update(lab, db, sid):
    state = read(lab, db, sid)
    if not state or not state["enabled"] or revoked(lab, db, sid):
        return
    p, a = lab.p, lab.a
    rows = db.execute(
        sa.select(p.c.request, p.c.plan, p.c.model_id, a.c.hits)
        .join(a)
        .where(p.c.study == sid, p.c.split == "practice")
        .order_by(p.c.sequence)
    )
    samples = [
        (features(r.request["target"]), int(r.hits == 12), r.plan["baseline"])
        for r in rows
        if r.plan and r.plan["model"] == r.model_id
    ]
    state["count"] = len(samples)
    while (n := FIRST + STEP * len(state["runs"])) <= len(samples):
        train(state, samples[:n])
    origin = imported(lab, db, sid)
    if origin and origin.get("validate_after") == len(samples):
        if state["active"]:
            net = state["runs"][state["active"] - 1]["weights"]
            if (
                sum(
                    (forward(net, x)[1] - y) ** 2 - (rule - y) ** 2
                    for x, y, rule in samples[-TEST:]
                )
                > 0
            ):
                while state["active"]:
                    active = state["active"]
                    state["active"] = state["runs"][active - 1]["parent"]
                    state["events"].append(
                        {"from": active, "to": state["active"], "count": len(samples)}
                    )
                state["enabled"] = False
        origin.pop("validate_after")
        db.execute(
            lab.transfers.update()
            .where(lab.transfers.c.study == sid)
            .values(state=origin)
        )
    db.execute(
        lab.learners.update().where(lab.learners.c.study == sid).values(state=state)
    )


def inspect(lab, sid):
    with lab.engine.connect() as db:
        state = read(lab, db, sid)
        if state:
            state["archived"] = archived(lab, db, sid)
            state["revoked"] = bool(revoked(lab, db, sid))
            state["next"] = FIRST + STEP * len(state["runs"])
            for run in state["runs"]:
                del run["weights"]
        return state


def rollback(lab, sid):
    with lab.engine.begin() as db:
        job = db.execute(
            sa.select(lab.jobs).where(lab.jobs.c.study == sid).with_for_update()
        ).one_or_none()
        state = read(lab, db, sid)
        pending = db.scalar(
            sa.select(lab.p.c.id)
            .outerjoin(lab.a)
            .where(lab.p.c.study == sid, lab.a.c.id.is_(None))
        )
        if (
            not state
            or not job
            or job.inflight
            or pending
            or job.status not in ("paused", "completed", "exhausted")
            or not (state["enabled"] or state["active"])
        ):
            raise ValueError("Pause between cases before rolling back")
        active = state["active"]
        state["active"] = state["runs"][active - 1]["parent"] if active else 0
        state["enabled"] = False
        state["events"].append(
            {"from": active, "to": state["active"], "count": state["count"]}
        )
        db.execute(
            lab.learners.update().where(lab.learners.c.study == sid).values(state=state)
        )
