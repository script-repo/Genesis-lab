"""Practice-only adaptive routing. No tournament or promotion code calls this module."""

import math
import time

import httpx
import sqlalchemy as sa

from . import neural
from .formula import canonical, evaluate, prompt
from .providers import ERRORS, answer, choice

OPTIONS = {
    "pass": "All twelve predictions correct",
    "miss": "At least one incorrect prediction",
}


def auxiliary(lab, sid, url, body):
    j = lab.jobs
    with lab.engine.begin() as db:
        job = db.execute(sa.select(j).where(j.c.study == sid).with_for_update()).one()
        remaining = job.profile["cases"] - lab.total(db, sid)
        if (
            job.status != "running"
            or job.deadline <= time.time()
            or job.calls + remaining >= job.profile["calls"]
        ):
            return None
        db.execute(j.update().where(j.c.study == sid).values(calls=j.c.calls + 1))
    with httpx.Client(timeout=10, trust_env=False) as c:
        return c.post(url, json=body).raise_for_status().json()


def forecast(call, judge, family, history, model):
    name = judge.engine + "/" + judge.model
    state = {
        "family": family,
        "solver": model,
        "recent_passes": sum(r.hits == 12 for r in history),
        "recent_cases": len(history),
        "policy": "v5",
    }
    body = {
        "model": judge.model,
        "state": state,
        "questions": {
            "route": choice("Will the primary solver pass this case?", OPTIONS)
        },
    }
    start = time.monotonic()
    try:
        data = call(judge.url + "/systemone", body)
        if data is None:
            return {"engine": name, "status": "no spare call"}
        label, probs = answer(data["answers"]["route"], OPTIONS)
        return {
            "engine": name,
            "choice": label,
            "probability": probs["pass"],
            "ms": round((time.monotonic() - start) * 1000),
        }
    except ERRORS:
        return {"engine": name, "status": "abstain"}


def benchmark(history, name):
    paired = [
        (j["probability"], int(r.hits == 12), r.plan["baseline"])
        for r in history
        if r.plan and r.plan["model"] == r.model_id
        for j in r.plan["judges"]
        if j["engine"] == name and "probability" in j
    ]
    n = len(paired)
    brier = sum((p - y) ** 2 for p, y, _ in paired) / max(n, 1)
    reference = sum((b - y) ** 2 for _, y, b in paired) / max(n, 1)
    return paired, brier, reference


def cosine(a, b):
    score = sum(x * y for x, y in zip(a, b, strict=True)) / (
        math.hypot(*a) * math.hypot(*b)
    )
    if not math.isfinite(score):
        raise ValueError("invalid embedding")
    return score


def rank(call, policy, target, examples, history):
    if len(examples) < 2:
        return examples
    scores = {}
    for index, e in enumerate(examples):
        outcomes = [r.hits == 12 for r in history if e["id"] in r.source_ids]
        mae = sum(
            abs(evaluate(e["content"]["solution"], x) - y) for x, y in target["pairs"]
        ) / len(target["pairs"])
        scores[e["id"]] = (
            1 / (1 + mae)
            + (sum(outcomes) + 1) / (len(outcomes) + 2)
            + 0.1 / (1 + index)
        )
    text = canonical(target)
    if policy.embeddings:
        try:
            inputs = [text] + [
                canonical({k: e["content"][k] for k in target}) for e in examples
            ]
            data = call(
                policy.embeddings.url + "/embeddings",
                {"model": policy.embedding_model, "input": inputs},
            )
            vectors = {r["index"]: r["embedding"] for r in data["data"]}
            boosts = [cosine(vectors[0], vectors[i + 1]) for i in range(len(examples))]
            for e, v in zip(examples, boosts, strict=True):
                scores[e["id"]] += v / 4
        except ERRORS:
            pass
    if policy.redis:
        try:
            data = call(
                policy.redis.url + "/long-term-memory/search?optimize_query=false",
                {"text": text, "limit": 8},
            )
            matches = {m["text"] for m in data["memories"]}
            for e in examples:
                if canonical(e["content"]) in matches:
                    scores[e["id"]] += 0.15
        except ERRORS:
            pass
    return sorted(examples, key=lambda e: -scores[e["id"]])[:2]


def index(lab, sid, key, policy):
    if policy.redis:
        with lab.engine.connect() as db:
            e = lab.e
            content = db.scalar(
                sa.select(e.c.content)
                .select_from(lab.a.join(e).outerjoin(lab.r))
                .where(lab.a.c.problem == key, lab.r.c.id.is_(None))
            )
        if content:
            try:
                auxiliary(
                    lab,
                    sid,
                    policy.redis.url + "/long-term-memory/",
                    {"memories": [{"text": canonical(content)}], "deduplicate": True},
                )
            except ERRORS:
                pass


def plan(lab, sid, key, profile, policy):
    p, a = lab.p, lab.a
    with lab.engine.connect() as db:
        row = db.execute(
            sa.select(p).where(p.c.id == key, p.c.study == sid, p.c.split == "practice")
        ).one()
        if row.plan:
            return row.plan, prompt(row.request["target"], row.request["examples"])
        family = row.family
        history = db.execute(
            sa.select(p.c.plan, p.c.model_id, a.c.hits, p.c.source_ids)
            .join(a)
            .where(p.c.study == sid, p.c.family == family, p.c.split == "practice")
            .order_by(p.c.sequence.desc())
        ).all()
        network = neural.forecast(lab, db, sid, row.request["target"])
        examples = lab.eligible(db, sid, family, 16)

    def call(url, body):
        return auxiliary(lab, sid, url, body)

    primary = profile.model
    specialist = policy.specialists.get(family)
    primary_rows = [r for r in history if r.plan and r.plan["model"] == primary]
    baseline = (1 + sum(r.hits == 12 for r in primary_rows)) / (len(primary_rows) + 2)
    confidence = baseline
    judges = []
    for judge in policy.judges:
        j = forecast(call, judge, family, primary_rows, primary)
        judges.append(j)
        if "probability" not in j:
            continue
        pairs, error, reference = benchmark(history, j["engine"])
        bucket = [
            y for prob, y, _ in pairs if (prob >= 0.5) == (j["probability"] >= 0.5)
        ]
        calibrated = (sum(bucket) + 1) / (len(bucket) + 2)
        j.update(
            samples=len(pairs), brier=error, reference=reference, calibrated=calibrated
        )
        if (
            policy.influence
            and len(pairs) >= 12
            and len(bucket) >= 4
            and error < reference
        ):
            confidence = (confidence + calibrated) / 2
            j["active"] = True
    if network:
        confidence = network["probability"]
    model = primary
    reason = "primary"
    if (
        specialist
        and confidence < 0.6
        and len(primary_rows) >= 2
        and len(history) % 5 != 4
    ):
        trials = [r for r in history if r.plan and r.plan["model"] == specialist]
        if (
            len(trials) < 2
            or (1 + sum(r.hits == 12 for r in trials)) / (len(trials) + 2) > confidence
        ):
            model = specialist
            reason = "specialist trial" if len(trials) < 2 else "higher pass rate"
    target = row.request["target"]
    chosen = rank(call, policy, target, examples, history)
    while True:
        text = prompt(target, [e["content"] for e in chosen])
        if len(text.encode()) + profile.tokens + 128 <= policy.context:
            break
        if not chosen:
            raise RuntimeError("Insufficient context")
        chosen.pop()
    result = {
        "network": network,
        "model": model,
        "reason": reason,
        "baseline": baseline,
        "confidence": confidence,
        "judges": judges,
        "examples": len(chosen),
    }
    with lab.engine.begin() as db:
        valid = {e["id"] for e in lab.eligible(db, sid, family, 16)}
        if any(e["id"] not in valid for e in chosen):
            raise RuntimeError("Revoked example")
        db.execute(
            p.update()
            .where(p.c.id == key)
            .values(
                plan=result,
                source_ids=[e["id"] for e in chosen],
                request={"target": target, "examples": [e["content"] for e in chosen]},
            )
        )
    return result, text
