"""Read-only operator probes. Optional HTTP calls target the configured local service."""

import math
import statistics
import time

import httpx
import psutil
import sqlalchemy as sa

from . import policy, router
from .formula import canonical
from .providers import ERRORS


def measure(operation, iterations):
    elapsed = []
    errors = hits = 0
    psutil.cpu_percent()
    start = time.process_time()
    for _ in range(iterations):
        t = time.perf_counter()
        try:
            hits += int(operation())
        except ERRORS:
            errors += 1
        elapsed.append((time.perf_counter() - t) * 1000)
        if errors >= 3:
            break
    return {
        "samples": len(elapsed),
        "hits": hits,
        "errors": errors,
        "median_ms": round(statistics.median(elapsed), 3),
        "p95_ms": round(sorted(elapsed)[math.ceil(len(elapsed) * 0.95) - 1], 3),
        "client_cpu_ms": round((time.process_time() - start) * 1000, 3),
        "host_cpu_percent": psutil.cpu_percent(),
    }


def run(lab, name, family, iterations, redis):
    endpoint = policy.load().redis if redis else None
    if redis and not endpoint:
        raise ValueError("Configure a loopback Redis Agent Memory endpoint first")
    with lab.engine.connect() as db:
        sid = db.scalar(sa.select(lab.s.c.id).where(lab.s.c.name == name))
        examples = lab.eligible(db, sid, family, 16, adaptive=True)
        if not examples:
            raise ValueError("No active examples for this study and family")
        content = examples[0]["content"]
    target = {k: content[k] for k in ("family", "pairs")}

    def lookup():
        with lab.engine.connect() as db:
            return any(
                e["content"] == content
                for e in lab.eligible(db, sid, family, 16, adaptive=True)
            )

    result = {"family": family, "sql": measure(lookup, iterations), "redis": None}
    if endpoint:
        with httpx.Client(timeout=3, trust_env=False) as client:

            def post(url, body):
                return client.post(url, json=body).raise_for_status().json()

            def search():
                matches = router.search_cache(post, endpoint, sid, target)
                return canonical(content) in matches

            result["redis"] = measure(search, iterations)
    return result
