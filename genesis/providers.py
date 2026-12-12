"""One optional second opinion per failed public practice problem."""

import os
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
import sqlalchemy as sa

from .formula import FIELDS, WEIGHTS, Case, canonical, prompt
from .policy import BASES, load

METER_BLOCK = 253402300799  # Indefinite until operator review.

ERRORS = (
    httpx.HTTPError,
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
)


def choice(question, options):
    return {"type": "choice", "instructions": question, "criteria": options}


def answer(data, options):
    probs = data["probabilities"]
    label = data["choice"]
    if (
        set(probs) != set(options)
        or label not in options
        or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in probs.values())
        or abs(sum(probs.values()) - 1) > 0.001
        or probs[label] != max(probs.values())
    ):
        raise ValueError("Invalid distribution")
    return label, probs


def values(k):
    return {
        ("n" if n < 0 else "p") + str(abs(n)): str(n)
        for n in (range(2, 8) if k == "k" else WEIGHTS)
    }


def payload(pool, target):
    text = prompt(target, [])
    if pool.provider == "jev":
        return "/systemone", {
            "model": pool.model,
            "state": text,
            "questions": {
                k: choice(f"Choose the integer value of {k}", values(k))
                for k in FIELDS[target["family"]]
            },
        }
    body = {
        "model": pool.model,
        "temperature": 0,
        "max_tokens": pool.output,
        "messages": [{"role": "user", "content": text}],
    }
    return ("/messages" if pool.provider == "anthropic" else "/chat/completions"), body


def output(provider, data, family):
    if provider == "jev":
        result = {"family": family}
        for k in FIELDS[family]:
            opts = values(k)
            result[k] = int(opts[answer(data["answers"][k], opts)[0]])
        return canonical(result)
    if provider == "anthropic":
        return data["content"][0]["text"]
    return data["choices"][0]["message"]["content"]


def window(pool, rows, now):
    today = datetime.fromtimestamp(now, UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    first = today.replace(day=1)
    monday = today - timedelta(days=today.weekday())
    reset = (
        today + timedelta(days=1)
        if pool.reset == "daily"
        else monday + timedelta(days=7)
        if pool.reset == "weekly"
        else (first + timedelta(days=32)).replace(day=1)
    )
    items = [r for r in rows if r.pool == pool.id]
    month = [r for r in items if r.started >= first.timestamp()]
    day = [r for r in month if r.started >= today.timestamp()]
    week = [r for r in items if r.started >= monday.timestamp()]
    minute = [r for r in items if r.started > now - 60]
    left = (
        min(
            pool.daily_tokens - sum(r.tokens for r in day),
            pool.monthly_tokens - sum(r.tokens for r in month),
            pool.weekly_tokens - sum(r.tokens for r in week)
            if pool.weekly_tokens
            else 10**13,
        )
        - pool.reserve_tokens
    )
    spend = sum(r.cost for r in month)
    bound = pool.input_bound + pool.output
    reason = "ready"
    if any(r.until == METER_BLOCK for r in items):
        reason = "meter blocked"
    elif any(r.until > now for r in items):
        reason = "cooldown"
    elif len(minute) >= pool.rpm or sum(r.tokens for r in minute) + bound > pool.tpm:
        reason = "rate limit"
    elif (
        (pool.weekly_requests and len(week) >= pool.weekly_requests)
        or len(day) >= pool.daily_requests
        or len(month) >= pool.monthly_requests
    ):
        reason = "request limit"
    elif left < bound:
        reason = "token reserve"
    elif spend + pool.max_call_micro_usd > pool.monthly_micro_usd:
        reason = "spend limit"
    held = sum(r.tokens for r in month if not r.result.get("metered"))
    return {
        "pool": pool.id,
        "provider": pool.provider,
        "model": pool.model,
        "status": reason,
        "used": sum(r.tokens for r in month) - held,
        "reserved": held,
        "remaining": max(0, left),
        "cost_bound": spend,
        "reset": reset.timestamp(),
        "requests": len(month),
        "recoveries": sum(r.result.get("hits") == 12 for r in month),
    }


def history(db, t, now):
    start = (
        datetime.fromtimestamp(now, UTC)
        .replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    return db.execute(
        sa.select(t).where(
            sa.or_(t.c.started >= min(start, now - 7 * 86400), t.c.until > now)
        )
    ).all()


def reserve(lab, sid, key, policy):
    t, j, p, a = lab.ledger, lab.jobs, lab.p, lab.a
    with lab.engine.begin() as db:
        # Shared write lock also serializes SQLite writers. Commit before HTTP.
        lab.put(db, "quota", time.time())
        now = time.time()
        job = db.execute(sa.select(j).where(j.c.study == sid).with_for_update()).one()
        if (
            job.status != "running"
            or job.deadline <= now
            or job.routing != policy.pin("hybrid")
            or job.routing != load().pin("hybrid")
            or lab.evo.read(db, sid) is not None
            or db.scalar(sa.select(t.c.problem).where(t.c.problem == key))
        ):
            return
        row = db.execute(
            sa.select(p)
            .join(a)
            .where(
                p.c.study == sid, p.c.id == key, p.c.split == "practice", a.c.hits < 12
            )
        ).first()
        if not row or not row.plan:
            return
        case = Case(**row.case_data)
        target = case.public(len(row.request["target"]["pairs"]) == 8)
        if target != row.request["target"]:
            return
        rows = history(db, t, now)
        failures = sum(r["hits"] < 12 for r in lab.recent(db, sid, row.family))
        reason = "await repeated misses"
        if (
            job.calls + job.profile["cases"] - lab.total(db, sid)
            >= job.profile["calls"]
        ):
            reason = "no spare call"
        elif failures >= policy.min_failures or row.plan["baseline"] <= 0.35:
            candidates = []
            reason = "no eligible pool"
            for pool in policy.pools:
                info = window(pool, rows, now)
                secret = os.getenv("GENESIS_KEY_" + pool.provider.upper())
                path, body = payload(pool, target)
                if info["status"] != "ready":
                    reason = info["status"]
                elif not secret:
                    reason = "missing key"
                elif len(canonical(body).encode()) + 256 > pool.input_bound:
                    reason = "input bound"
                else:
                    candidates.append(
                        (
                            (
                                pool.max_call_micro_usd > 0,
                                info["reset"],
                                -(info["recoveries"] + 1) / (info["requests"] + 2),
                                pool.id,
                            ),
                            pool,
                            path,
                            body,
                            secret,
                        )
                    )
            if candidates:
                _, pool, path, body, secret = min(candidates)
                db.execute(
                    j.update().where(j.c.study == sid).values(calls=j.c.calls + 1)
                )
                db.execute(
                    t.insert().values(
                        problem=key,
                        pool=pool.id,
                        started=now,
                        until=0,
                        tokens=pool.input_bound + pool.output,
                        cost=pool.max_call_micro_usd,
                        result={
                            "status": "uncertain",
                            "provider": pool.provider,
                            "model": pool.model,
                        },
                    )
                )
                return pool, path, body, secret, case
        db.execute(
            p.update().where(p.c.id == key).values(plan={**row.plan, "denied": reason})
        )


def retry_after(value, now):
    try:
        return max(now + 60, now + int(value))
    except (ValueError, OverflowError):
        try:
            return max(now + 60, parsedate_to_datetime(value).timestamp())
        except (ValueError, TypeError, OverflowError):
            return now + 86400


def opinion(lab, sid, key, policy):
    ticket = reserve(lab, sid, key, policy)
    if not ticket:
        return
    pool, path, body, secret, case = ticket
    headers = (
        {"x-api-key": secret, "anthropic-version": "2023-06-01"}
        if pool.provider == "anthropic"
        else {"Authorization": "Bearer " + secret}
    )
    result = {"status": "uncertain", "provider": pool.provider, "model": pool.model}
    start = time.monotonic()
    changes = {}
    try:
        with httpx.Client(
            trust_env=False, timeout=30, follow_redirects=False
        ) as client:
            response = client.post(
                BASES[pool.provider] + path, headers=headers, json=body
            )
        if response.status_code == 429:
            changes["until"] = retry_after(
                response.headers.get("Retry-After", ""), time.time()
            )
            result["status"] = "rate limited"
        data = response.raise_for_status().json()
        usage = data.get("usage") if isinstance(data, dict) else None
        if not isinstance(usage, dict):
            usage = {}
        i = usage.get("prompt_tokens", usage.get("input_tokens"))
        o = usage.get("completion_tokens", usage.get("output_tokens"))
        if (
            type(i) != int
            or type(o) != int
            or not 0 < i <= pool.input_bound
            or not 0 <= o <= pool.output
            or usage.get("total_tokens", i + o) != i + o
        ):
            if type(i) == int and type(o) == int and 0 < i < 10**12 and 0 <= o < 10**12:
                changes["tokens"] = max(pool.input_bound + pool.output, i + o)
            changes["until"] = METER_BLOCK
            result["status"] = "meter blocked"
            raise ValueError("unreliable meter")
        changes["tokens"] = i + o
        result.update(metered=True, input=i, output=o)
        hits = case.score(output(pool.provider, data, case.family))[1]
        result.update(status="recovered" if hits == 12 else "missed", hits=hits)
    except ERRORS:
        changes.setdefault("until", time.time() + 86400)
    result["ms"] = round((time.monotonic() - start) * 1000)
    with lab.engine.begin() as db:
        db.execute(
            lab.ledger.update()
            .where(lab.ledger.c.problem == key)
            .values(result=result, **changes)
        )
