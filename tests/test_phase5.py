import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import sqlalchemy as sa
from fastapi.testclient import TestClient

from genesis import policy, providers, router
from genesis.formula import canonical
from genesis.jobs import Profile
from genesis.web import app

URL = "http://127.0.0.1:10100/inference/v1"


def pool(**changes):
    cfg = {
        "id": "home",
        "provider": "groq",
        "model": "teacher",
        "plan": "subscription",
        "api_authorized": True,
        "hard_cap_confirmed": True,
        "rpm": 10,
        "tpm": 10000,
        "daily_requests": 20,
        "monthly_requests": 200,
        "daily_tokens": 50000,
        "monthly_tokens": 100000,
        "reserve_tokens": 5000,
        "input_bound": 2048,
        "output": 256,
    }
    return policy.Pool(**{**cfg, **changes})


class Routing(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.enterContext(
            patch.dict(
                os.environ,
                GENESIS_DB_URL=f"sqlite:///{d.name}/lab.sqlite",
                GENESIS_KEY_GROQ="fake-key",
            )
        )
        self.client = self.enterContext(TestClient(app))
        self.lab = app.state.lab
        self.cfg = policy.Policy(pools=[pool()], min_failures=1)
        self.enterContext(patch("genesis.policy.load", return_value=self.cfg))
        self.enterContext(patch("genesis.providers.load", return_value=self.cfg))
        self.solve = self.enterContext(
            patch.object(Profile, "solve", return_value=("{}", {}))
        )
        self.post = self.enterContext(
            patch.object(httpx.Client, "post", side_effect=self.reply)
        )
        self.setup_profile()

    def setup_profile(self, cases=1, calls=5):
        with self.lab.engine.begin() as db:
            self.lab.put(
                db,
                "profile",
                Profile(model="main", url=URL, cases=cases, calls=calls).model_dump(),
            )

    def reply(self, url, **kw):
        with self.lab.engine.connect() as db:
            case = db.scalar(sa.select(self.lab.p.c.case_data))
            self.assertEqual(db.scalar(sa.select(self.lab.ledger.c.tokens)), 2304)
        self.assertEqual(url, "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(kw["headers"]["Authorization"], "Bearer fake-key")
        payload = json.loads(
            kw["json"]["messages"][0]["content"].split("remainder. ")[1]
        )
        self.assertEqual(
            payload,
            {
                "examples": [],
                "target": {"family": case["family"], "pairs": case["observations"]},
            },
        )
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "usage": {"prompt_tokens": 107, "completion_tokens": 28},
                "choices": [{"message": {"content": canonical(case["truth"])}}],
            },
        )

    def start(self, mode="hybrid"):
        sid = self.lab.schedule("private name", 0, mode=mode)
        self.lab.tick()
        return sid

    def getrows(self, sid):
        return self.client.get("/api/details/" + sid).json()

    def test_only_metadata_retained(self):
        sid = self.start()
        r = self.getrows(sid)[0]
        self.assertEqual(r["hits"], 0)
        self.assertEqual(r["opinion"]["hits"], 12)
        self.assertIsNone(r["example"])
        self.assertEqual(self.lab.replay("private name")["passes"], 0)
        self.assertNotIn("fake-key", str(r))
        self.assertNotIn("content", str(r["opinion"]))
        info = self.client.get("/api/routing").json()["pools"][0]
        self.assertEqual(
            (info["used"], info["reserved"], info["recoveries"]), (135, 0, 1)
        )
        self.assertEqual(self.client.get("/api/state").json()["jobs"][0]["calls"], 2)

    def test_uncertain_keeps_bound(self):
        self.post.side_effect = httpx.ReadTimeout("secret")
        sid = self.start()
        self.assertEqual(self.getrows(sid)[0]["opinion"]["status"], "uncertain")
        self.lab.tick()
        self.post.assert_called_once()
        info = self.client.get("/api/routing").json()["pools"][0]
        self.assertEqual((info["reserved"], info["status"]), (2304, "cooldown"))

    def test_invalid_meter_and_redirect_hold_full_reservation(self):
        self.cfg.pools = [pool(tpm=20000)]
        for status in (200, 307):
            with self.subTest(status=status):
                self.post.side_effect = lambda url, status=status, **kw: httpx.Response(
                    status,
                    request=httpx.Request("POST", url),
                    headers={"Location": "https://invalid.example"},
                    json={"usage": {"prompt_tokens": 9000, "completion_tokens": 128}},
                )
                sid = self.lab.schedule("case" + str(status), 0, mode="hybrid")
                self.lab.tick()
                result = self.getrows(sid)[0]["opinion"]
                self.assertEqual(
                    result["status"], "meter blocked" if status == 200 else "uncertain"
                )
                with self.lab.engine.begin() as db:
                    self.assertEqual(
                        db.scalar(sa.select(sa.func.sum(self.lab.ledger.c.tokens))),
                        9128 if status == 200 else 11432,
                    )
                    db.execute(self.lab.ledger.update().values(until=0))
        self.assertEqual(self.post.call_count, 2)

    def test_hybrid_preserves_future_local_calls(self):
        self.setup_profile(2, 2)
        sid = self.start()
        self.assertEqual(self.getrows(sid)[0]["plan"]["denied"], "no spare call")
        self.post.assert_not_called()

    def test_shadow_gate(self):
        self.setup_profile(56, 112)
        self.cfg.judges = [policy.Decision(engine="kev", model="test", url=URL)]
        self.cfg.influence = True
        self.post.side_effect = lambda url, **kw: httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "answers": {
                    "route": {"choice": "miss", "probabilities": {"miss": 1, "pass": 0}}
                }
            },
        )
        sid = self.start("adaptive")
        for _ in range(55):
            with self.lab.engine.begin() as db:
                db.execute(self.lab.jobs.update().values(due=0))
            self.lab.tick()
        judges = [r["plan"]["judges"][0] for r in self.getrows(sid)]
        self.assertTrue(any(j.get("active") for j in judges))
        self.assertTrue(
            all(j.get("active", False) == (j["samples"] >= 12) for j in judges)
        )

    def test_429(self):
        self.post.side_effect = lambda url, **kw: httpx.Response(
            429, request=httpx.Request("POST", url), headers={"Retry-After": "7200"}
        )
        now = time.time()
        self.start()
        with self.lab.engine.connect() as db:
            r = db.execute(sa.select(self.lab.ledger)).one()
        self.assertGreaterEqual(r.until, now + 7200)
        self.assertEqual(r.result["status"], "rate limited")

    def test_isolation(self):
        with self.assertRaises(ValueError):
            self.lab.schedule("evo", 0, 1, "hybrid")
        self.start("adaptive")
        self.lab.schedule("fixed", 0)
        self.lab.tick()
        self.post.assert_not_called()
        self.cfg.pools.clear()
        with self.assertRaises(ValueError):
            self.lab.schedule("missing", 0, mode="hybrid")

    def test_no_remote_on_success(self):
        def correct(_):
            with self.lab.engine.connect() as db:
                return canonical(
                    db.scalar(sa.select(self.lab.p.c.case_data))["truth"]
                ), {}

        self.solve.side_effect = correct
        self.start()
        self.post.assert_not_called()

    def test_pause_and_policy_change(self):
        sid = self.lab.schedule("blocked", 0, mode="hybrid")
        self.cfg.min_failures = 2
        self.lab.tick()
        self.solve.assert_not_called()
        self.assertEqual(
            self.client.get("/api/state").json()["jobs"][0]["status"], "blocked"
        )
        self.cfg.min_failures = 1
        self.lab.control(sid, "resume")

        def pause(_):
            self.lab.control(sid, "pause")
            return "{}", {}

        self.solve.side_effect = pause
        self.lab.tick()
        self.post.assert_not_called()

    def test_one_reservation_across_workers(self):
        with patch.object(providers, "opinion"):
            sid = self.start()
        with self.lab.engine.begin() as db:
            db.execute(self.lab.jobs.update().values(status="running"))
            key = db.scalar(sa.select(self.lab.p.c.id))
            db.execute(self.lab.p.update().values(split="audit"))
        self.assertIsNone(providers.reserve(self.lab, sid, key, self.cfg))
        with self.lab.engine.begin() as db:
            db.execute(self.lab.p.update().values(split="practice"))
        with ThreadPoolExecutor(max_workers=4) as workers:
            tickets = list(
                workers.map(
                    lambda _: providers.reserve(self.lab, sid, key, self.cfg), range(4)
                )
            )
        self.assertEqual(sum(bool(x) for x in tickets), 1)

    def test_reserve_and_fallback(self):
        self.cfg.pools.insert(0, pool(id="other", provider="openai", daily_tokens=7000))
        with patch.dict(os.environ, GENESIS_KEY_OPENAI="other-key"):
            self.start()
        self.post.assert_called_once()

    def test_no_spare_calls(self):
        self.setup_profile(1, 1)
        self.cfg.judges = [policy.Decision(engine="kev", model="k", url=URL)]
        sid = self.start()
        self.assertEqual(
            self.getrows(sid)[0]["plan"]["judges"][0]["status"], "no spare call"
        )
        self.post.assert_not_called()

    def test_adaptive_specialist(self):
        self.setup_profile(16, 16)
        self.cfg.specialists = dict.fromkeys(policy.FIELDS, "specialist")
        with patch.object(Profile, "models", return_value=["specialist", "main"]):
            sid = self.start("adaptive")
        for _ in range(15):
            with self.lab.engine.begin() as db:
                db.execute(self.lab.jobs.update().values(due=0))
            self.lab.tick()
        rows = self.getrows(sid)
        self.assertEqual(len(rows), 16)
        self.assertTrue(any(r["plan"]["model"] == "specialist" for r in rows))
        for family in policy.FIELDS:
            routes = [r["plan"]["model"] for r in rows if r["family"] == family]
            self.assertEqual(routes[:2], ["main"] * min(2, len(routes)))
            if len(routes) > 2:
                self.assertEqual(routes[2], "specialist")


class Contracts(unittest.TestCase):
    def test_systemone(self):
        for invalid in (
            {"pass": float("nan"), "miss": 0},
            {"pass": 1},
            {"pass": 0.7, "miss": 0.5},
            {"pass": True, "miss": False},
        ):
            with self.assertRaises(ValueError):
                providers.answer(
                    {"choice": "pass", "probabilities": invalid}, router.OPTIONS
                )

        def call(url, body):
            self.assertEqual(url, URL + "/systemone")
            return {
                "answers": {
                    "route": {
                        "choice": "pass",
                        "probabilities": {"pass": 0.8, "miss": 0.2},
                    }
                }
            }

        for name in ("kev", "laya", "jev"):
            judge = policy.Decision(engine=name, model="v1", url=URL)
            self.assertEqual(
                router.forecast(call, judge, "linear", [], "solver")["probability"], 0.8
            )

    def test_jev_and_anthropic(self):
        for provider in policy.BASES:
            path, body = providers.payload(
                pool(provider=provider), {"family": "linear", "pairs": [[1, 2]]}
            )
            if provider == "jev":
                self.assertEqual(path, "/systemone")
                answers = {
                    k: {
                        "choice": "p1",
                        "probabilities": {x: int(x == "p1") for x in q["criteria"]},
                    }
                    for k, q in body["questions"].items()
                }
                self.assertEqual(
                    json.loads(
                        providers.output(provider, {"answers": answers}, "linear")
                    ),
                    {"family": "linear", "a": 1, "b": 1},
                )
            elif provider == "anthropic":
                self.assertEqual(path, "/messages")
                self.assertEqual(
                    providers.output(provider, {"content": [{"text": "ok"}]}, "linear"),
                    "ok",
                )
            else:
                self.assertEqual(path, "/chat/completions")

    def test_limits(self):
        now = 1797062410
        row = SimpleNamespace(
            pool="home", started=now - 1, tokens=200, cost=12, until=0, result={}
        )
        for changes, reason in [
            ({"rpm": 1}, "rate limit"),
            ({"weekly_requests": 1}, "request limit"),
            ({"daily_requests": 1}, "request limit"),
            ({"monthly_tokens": 7400}, "token reserve"),
            (
                {"plan": "metered", "max_call_micro_usd": 12, "monthly_micro_usd": 20},
                "spend limit",
            ),
        ]:
            self.assertEqual(
                providers.window(pool(**changes), [row], now)["status"], reason
            )
        row.cost = 0
        self.assertEqual(
            providers.window(pool(daily_requests=1), [row], now + 86400)["status"],
            "ready",
        )
        for changes in (
            {"api_authorized": False},
            {"provider": "untrusted"},
            {"hard_cap_confirmed": False},
            {"plan": "metered"},
        ):
            with self.assertRaises(ValueError):
                pool(**changes)

    def test_memory_hints_only(self):
        target = {"family": "linear", "pairs": [[1, 3]]}
        examples = [
            {
                "id": str(i),
                "content": {**target, "solution": {"family": "linear", "a": 1, "b": i}},
            }
            for i in (1, 2, 3)
        ]
        config = policy.Policy(
            redis={"url": URL}, embeddings={"url": URL}, embedding_model="embed"
        )

        def hints(url, body):
            if url.endswith("embeddings"):
                return {"data": [{"index": i, "embedding": [1, 0]} for i in range(4)]}
            return {"memories": [{"text": "foreign"}]}

        for call in [hints, lambda *_: None]:
            chosen = router.rank(call, config, target, examples, [])
            self.assertEqual(chosen[0]["id"], "2")
            self.assertEqual(len(chosen), 2)
