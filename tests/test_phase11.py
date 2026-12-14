import json
import shutil
import tempfile
import threading
import unittest
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa

from genesis import bench_tools as tools
from genesis import (
    rehearsal,
    release,
    transfer,
    verify,
)
from genesis import workshop as w
from genesis.formula import canonical
from genesis.jobs import Profile


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = rehearsal.open_lab(self.root / "lab.sqlite")
        self.addCleanup(self.lab.engine.dispose)
        self.sid = self.lab.schedule("fixture", 0, mode="workshop")
        with self.lab.engine.begin() as db:
            db.execute(self.lab.s.update().values(seed=bytes(32)))

    def events(self, lab=None):
        lab = lab or self.lab
        with lab.engine.connect() as db:
            return w.history(lab, db, self.sid)

    def test_closed_interpreter(self):
        for d in tools.OPS:
            c = w.draw("a" * 64, {"domain": d, "level": 1})
            t = c["target"]
            for raw in [
                '{"steps":["exec","eval","open"]}',
                "import os",
                '{"steps":[],"steps":["reverse","left","double"]}',
                "[]",
                '{"steps":[[],1,2]}',
                "x" * 1025,
            ]:
                self.assertFalse(w.steps(t, raw))
            expected = tools.compare(t, [[]], [])
            self.assertEqual(expected, w.isolated(t, [[]], []))
            self.assertEqual(expected["direct"]["trace"][0]["matches"], 0)
            self.assertLessEqual(expected["skills"]["tested"], 48)
            self.assertNotIn("hidden", w.render({"target": t}))
            self.assertNotIn(c["function_hash"], w.render({"target": t}))
        with self.assertRaises(ValueError):
            tools.run([], ["unknown"])

    def test_correct_first_no_revision(self):
        def solve(profile, text):
            self.assertEqual(profile.tokens, 128)
            target = json.loads(text.splitlines()[-1])
            ops = list(tools.OPS[target["family"]])
            token = self.pending().fingerprint
            # Fixture oracle, the actual model receives no token.
            seq = [ops.pop(int(token[i : i + 4], 16) % len(ops)) for i in (0, 4, 8)]
            return canonical({"steps": seq}), {"completion_tokens": 7}

        with patch.object(Profile, "solve", solve):
            for _ in range(8):
                rehearsal.tick(self.lab)
        report = w.report(self.events())
        for stats in report["all"].values():
            self.assertEqual(stats["passes"], 8)
            self.assertEqual(stats["calls"], 8)
            self.assertEqual(stats["completion_tokens"], 56)
        self.assertTrue(report["library"])
        self.assertEqual(report["library"], w.library(self.events()[:6]))
        self.assertEqual(report["next"]["level"], 2)
        self.assertEqual(report["checks"]["skills"]["total"], 2)

    def pending(self):
        with self.lab.engine.connect() as db:
            return db.execute(
                sa.select(self.lab.p).order_by(self.lab.p.c.sequence.desc())
            ).first()

    def test_revision_resume(self):
        calls = []

        def solve(profile, text):
            calls.append((text, profile.tokens))
            return "not-a-program", {"completion_tokens": 3}

        with patch.object(Profile, "solve", solve):
            for _ in range(6):
                rehearsal.tick(self.lab)
                if (
                    self.pending().request.get("feedback")
                    and "arms" not in self.pending().request
                ):
                    break
            old = self.pending()
            self.assertIn("feedback", old.request)
            self.lab.control(self.sid, "pause")
            with self.assertRaises(ValueError):
                transfer.snapshot(self.lab, "fixture")
            self.lab.control(self.sid, "resume")
            rehearsal.tick(self.lab)
            self.assertEqual(calls[-1], (w.render(old.request), 192))
            self.assertEqual(self.events()[-1]["calls"], 2)
            self.assertNotIn(old.fingerprint, calls[-1][0])
            self.assertNotIn("hidden", calls[-1][0])
            self.lab.control(self.sid, "pause")
            transfer.snapshot(self.lab, "fixture")

    def test_budget(self):
        with self.lab.engine.begin() as db:
            db.execute(
                self.lab.jobs.update().values(
                    profile=Profile(model="offline-v1", cases=8, calls=8).model_dump()
                )
            )
        rehearsal.finish(self.lab)
        self.assertEqual(len(self.events()), 8)
        self.assertEqual(sum(e["calls"] for e in self.events()), 8)
        self.assertEqual(self.lab.replay("fixture")["attempts"], 8)
        with self.assertRaises(ValueError):
            self.lab.schedule("bad", 0, rounds=1, mode="workshop")

    def test_local_adapter(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                request = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                requests.append(request)
                answer = w.offline(request["messages"][0]["content"])
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [{"message": {"content": answer}}],
                            "usage": {"completion_tokens": 10, "prompt_tokens": 200},
                        }
                    ).encode()
                )

        server = self.enterContext(HTTPServer(("127.0.0.1", 0), Handler))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with self.lab.engine.begin() as db:
            db.execute(
                self.lab.jobs.update().values(
                    profile=Profile(
                        model="mock",
                        url=f"http://127.0.0.1:{server.server_port}/v1",
                        cases=16,
                        calls=32,
                    ).model_dump()
                )
            )
        rehearsal.finish(self.lab)
        stats = w.report(self.events())
        self.assertEqual(stats["shift"]["direct"]["total"], 2)
        self.assertEqual(
            stats["all"]["skills"]["completion_tokens"], 10 * len(requests)
        )
        self.assertTrue(any(r["max_tokens"] == 192 for r in requests))
        for r in requests:
            self.assertEqual(r["model"], "mock")
            for key in (
                "fingerprint",
                "hidden",
                "function_hash",
                "hits",
                "check",
                "shift",
            ):
                self.assertNotIn('"' + key + '"', r["messages"][0]["content"])
        data = transfer.snapshot(self.lab, "fixture")
        self.assertEqual(
            len(requests), sum(len(p["request"]["drafts"]) for p in data["problems"])
        )
        self.assertEqual(len(w.library(self.events())), len(stats["library"]))

    def test_skills_are_versioned_and_checks_frozen(self):
        def make(seq, check=False, hits=12):
            return {
                "domain": "signals",
                "chosen": "skills",
                "hits": hits,
                "check": check,
                "arms": {"skills": {"trace": [{"matches": 6, "steps": seq}]}},
            }

        a = make(["left", "double", "sum"])
        b = make(["left", "double", "diff"])
        evidence = [
            a,
            b,
            a,
            make(["left", "double", "ramp"], True),
            make(["left", "double", "flip"], hits=11),
        ]
        records = w.library(evidence)
        self.assertEqual(len(records), 3)
        old = next(x for x in records if x["steps"][-1] == "sum")
        new = next(x for x in records if x["steps"][-1] == "diff")
        self.assertEqual(
            (old["passes"], new["version"], new["parent"]), (2, 2, old["id"])
        )
        self.assertEqual(w.select(evidence, {"domain": "grids", "level": 1}), [])

    def test_counterfactual(self):
        t = {
            "family": "signals",
            "level": 1,
            "pairs": [
                [x, tools.run(x, ["left", "ramp", "offset"])]
                for x in ([1, 2, 4, 0, 2], [3, 2, 9, 1, 4])
            ],
        }
        arms = tools.compare(t, [["offset", "ramp", "left"]], [])
        self.assertLess(arms["direct"]["trace"][-1]["matches"], 2)
        self.assertEqual(arms["fixed"]["trace"][-1]["matches"], 2)
        self.assertEqual(arms["search"]["trace"][-1]["matches"], 2)

    def test_select_before_grading(self):
        x = [0, 1, 2, 3, 4]
        good = ["left", "ramp", "offset"]
        bad = ["double", "reverse", "sum"]
        target = {"family": "signals", "level": 1, "pairs": [[x, tools.run(x, good)]]}
        arms = {
            key: {"trace": [{"steps": good if key == "search" else bad}]}
            for key in tools.ARMS
        }
        for expected in (bad, good):
            case = {"hidden": [[x, tools.run(x, expected)]]}
            data, _, _ = w.finalize(
                case, {"target": target}, [{"usage": {}}], deepcopy(arms)
            )
            self.assertEqual(data["chosen"], "search")

    def test_replay(self):
        rehearsal.finish(self.lab)
        data = transfer.snapshot(self.lab, "fixture")
        self.assertEqual(data["study"]["curriculum"], 2)
        self.assertEqual(len(self.events()), 12)
        self.assertTrue(w.library(self.events()))
        self.assertIn(
            "Recoveries", release.markdown(release.summary(self.lab, "fixture"))
        )
        for k in ("arms", "drafts", "target", "lesson"):
            bad = deepcopy(data)
            bad["problems"][0]["request"][k] = []
            with self.assertRaises(ValueError):
                verify.validate(bad)
        bad = deepcopy(data)
        bad["problems"][0]["request"]["arms"]["direct"]["hits"] = 99
        with self.assertRaises(ValueError):
            verify.validate(bad)

    @unittest.skipUnless(
        shutil.which("age-keygen") and shutil.which("minisign"), "capsule tools"
    )
    def test_transfer(self):
        while len(self.events()) < 8:
            rehearsal.tick(self.lab)
        self.lab.control(self.sid, "pause")
        rehearsal.keys(self.root)
        dest = rehearsal.copy_study(self.lab, self.root, self.root / "copy")
        self.addCleanup(dest.engine.dispose)
        self.assertEqual(w.report(self.events(dest)), w.report(self.events()))
        transfer.bind(dest, "fixture")
        dest.control(self.sid, "resume")
        rehearsal.finish(dest)
        data = transfer.snapshot(dest, "fixture")
        tokens = [p["case_data"]["function_hash"] for p in data["problems"]]
        self.assertEqual(tokens[0][:8], tokens[8][:8])
        self.assertNotEqual(tokens[0], tokens[8])
