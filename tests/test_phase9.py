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

from genesis import population, rehearsal, transfer, verify
from genesis.cli import offline
from genesis.jobs import Profile


class PopulationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = rehearsal.open_lab(self.root / "source.sqlite")
        self.addCleanup(self.lab.engine.dispose)
        self.sid = self.lab.schedule("fixture", 0, mode="population")

    def view(self, lab=None):
        lab = lab or self.lab
        with lab.engine.connect() as db:
            return population.inspect(lab, db, self.sid)

    def test_practice(self):
        rehearsal.finish(self.lab)
        view = self.view()
        self.assertEqual(len(view["support"]), 9)
        self.assertTrue(all(r["trials"] for r in view["solvers"]))
        self.assertEqual(len(view["events"]), 12)
        self.assertTrue(
            any(e["sources"] for e in view["events"] if e["lead"] == "solver")
        )
        self.assertEqual(
            self.lab.recall("fixture", "linear", "linear")["examples"],
            self.lab.recall("fixture", "linear", "solver")["examples"],
        )
        with self.lab.engine.connect() as db:
            self.assertEqual(db.scalar(sa.select(self.lab.jobs.c.calls)), 12)
        data = transfer.snapshot(self.lab, "fixture")
        for field, value in [("lead", "solver"), ("checksum", "x"), ("stage", 2)]:
            bad = deepcopy(data)
            bad["study"]["population"]["decisions"][0][field] = value
            with self.assertRaises(ValueError):
                verify.validate(bad)

    def test_local_inference(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                request = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                calls.append((self.path, request))
                text = request["messages"][0]["content"]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"choices": [{"message": {"content": offline(text)}}]}
                    ).encode()
                )

        server = self.enterContext(HTTPServer(("127.0.0.1", 0), Handler))
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(server.shutdown)
        profile = Profile(
            url=f"http://127.0.0.1:{server.server_port}/v1",
            model="local-moe",
            cases=8,
            calls=8,
        )
        with self.lab.engine.begin() as db:
            db.execute(self.lab.jobs.update().values(profile=profile.model_dump()))
        rehearsal.finish(self.lab)
        self.assertEqual(len(calls), 8)
        events = self.view()["events"]
        self.assertEqual(len({(e["lead"], e["family"]) for e in events}), 8)
        for (path, request), event in zip(calls, events, strict=True):
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(request["model"], profile.model)
            text = request["messages"][0]["content"]
            self.assertTrue(text.startswith(population.SOLVERS[event["lead"]]))
            self.assertNotIn("hidden", text)
            self.assertNotIn("truth", text)
        transfer.snapshot(self.lab, "fixture")

    def test_pending(self):
        key, text = self.lab.prepare("fixture", "offline-v1")
        self.assertIn("slope", text)
        self.assertNotIn("hidden", text)
        self.lab.control(self.sid, "pause")
        self.lab.control(self.sid, "resume")
        self.assertEqual((key, text), self.lab.prepare("fixture", "offline-v1"))
        self.assertEqual(self.view()["events"], [])
        self.lab.finish("fixture", key, offline(text))
        self.assertEqual(self.view()["events"][0]["review"], "fit")

    def test_adaptation(self):
        with patch.object(Profile, "solve", return_value=("{}", {})):
            rehearsal.finish(self.lab)
        events = self.view()["events"]
        self.assertTrue(all(e["review"] == "invalid" for e in events))
        self.assertTrue(any(e["version"] == 1 and e["points"] == 8 for e in events))
        self.assertFalse(any(e["sources"] for e in events))
        transfer.snapshot(self.lab, "fixture")

    def test_competition(self):
        events = []
        for _ in range(64):
            plan = population.propose(events)
            events.append(
                {**plan, "review": "fit", "hits": 12 if plan["lead"] == "solver" else 0}
            )
        self.assertTrue(
            all(
                e["lead"] == "solver"
                for e in events
                if e["reason"] == "success estimate"
            )
        )
        self.assertTrue(
            any(e["lead"] != "solver" and e["reason"] == "exploration" for e in events)
        )
        rows = [
            {
                "family": "linear",
                "lead": "linear",
                "hits": h,
                "review": "fit",
                "stage": s,
                "version": s,
            }
            for h, s in [(0, 0), (12, 1), (12, 1)]
        ]
        rows.append(dict(rows[0], lead="solver"))
        history = [
            dict(r, family=f, lead=f if r["lead"] == "linear" else "solver")
            for f in ("linear", "absolute", "quadratic", "modulo")
            for r in rows + [rows[-1]]
        ]
        next_plan = population.propose(history)
        self.assertEqual((next_plan["version"], next_plan["stage"]), (2, 0))

    def test_isolation(self):
        with self.assertRaises(ValueError):
            self.lab.schedule("invalid", 0, 1, mode="population")
        with self.assertRaises(ValueError):
            self.lab.prepare("fixture", "offline-v1", split="audit")
        other = self.lab.schedule("normal", 0)
        with self.lab.engine.connect() as db:
            self.assertIsNone(population.inspect(self.lab, db, other))

    @unittest.skipUnless(
        shutil.which("age-keygen") and shutil.which("minisign"), "capsule tools"
    )
    def test_carry_forward(self):
        for _ in range(8):
            rehearsal.tick(self.lab)
        self.lab.control(self.sid, "pause")
        rehearsal.keys(self.root)
        dest = rehearsal.copy_study(self.lab, self.root, self.root / "copy")
        self.addCleanup(dest.engine.dispose)
        initial = self.view()
        self.assertEqual(initial, self.view(dest))
        transfer.bind(dest, "fixture")
        dest.control(self.sid, "resume")
        rehearsal.finish(dest)
        self.assertEqual(initial["events"], self.view(dest)["events"][:8])
        self.assertEqual(len(self.view(dest)["events"]), 12)
        transfer.snapshot(dest, "fixture")
