import json
import shutil
import tempfile
import threading
import unittest
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from genesis import knowledge, memory_benchmark, rehearsal, router, transfer, verify
from genesis.cli import offline
from genesis.formula import canonical, digest
from genesis.policy import Policy


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = rehearsal.open_lab(self.root / "lab.sqlite")
        self.addCleanup(self.lab.engine.dispose)
        self.lab.create("sample")
        with self.lab.engine.begin() as db:
            self.sid = self.lab.study(db, "sample").id

    def practice(self, split="practice", fail=False):
        key, text = self.lab.prepare("sample", "offline-v1", "linear", split)
        self.lab.finish("sample", key, "{}" if fail else offline(text))
        return key

    def view(self):
        with self.lab.engine.connect() as db:
            return knowledge.inspect(self.lab, db, self.sid)

    def archive(self, example, hidden=True):
        with self.lab.engine.begin() as db:
            knowledge.archive(self.lab, db, self.sid, example, hidden)

    def test_consolidation_and_scope(self):
        for _ in range(3):
            self.practice()
        self.practice("audit")
        self.practice("evaluation")
        self.practice(fail=True)
        state = self.view()
        self.assertEqual(state["families"]["linear"], {"trials": 4, "passes": 3})
        self.assertEqual(len(state["episodes"]), 4)
        self.assertEqual(sum(r["trials"] for r in state["methods"]), 4)
        self.assertEqual(state["facts"][-1]["uses"], 2)
        self.assertEqual(state["facts"][-1]["confidence"], 0.75)
        self.assertNotIn("hidden", str(state))
        self.assertNotIn("response", str(state))
        self.assertEqual(
            self.lab.recall("sample", "linear", "solver")["methods"],
            self.lab.recall("sample", "linear", "explorer")["methods"],
        )
        self.lab.create("other")
        with self.lab.engine.begin() as db, self.assertRaises(ValueError):
            knowledge.archive(
                self.lab,
                db,
                self.lab.study(db, "other").id,
                state["facts"][0]["id"],
                True,
            )

    def test_forgetting_and_integrity(self):
        self.practice()
        eid = self.view()["facts"][0]["id"]
        self.archive(eid)
        self.assertEqual(self.lab.recall("sample", "linear")["examples"], [])
        self.assertNotIn("solution", self.view()["facts"][0])
        self.archive(eid, False)
        self.assertEqual(self.lab.recall("sample", "linear")["examples"][0]["id"], eid)
        self.lab.prepare("sample", "offline-v1", "linear")
        with self.assertRaises(ValueError):
            self.archive(eid)
        self.practice()
        with self.lab.engine.begin() as db:
            db.execute(
                self.lab.e.update().where(self.lab.e.c.id == eid).values(checksum="bad")
            )
        self.assertEqual(self.view()["facts"][-1]["state"], "conflict")
        self.assertEqual(len(self.lab.recall("sample", "linear")["examples"]), 1)
        self.lab.revoke("sample", eid)
        with self.assertRaises(ValueError):
            self.archive(eid, False)

    def test_decay_and_deduplication(self):
        self.practice()
        with self.lab.engine.connect() as db:
            row = knowledge.evidence(self.lab, db, self.sid)[0]
        duplicate = SimpleNamespace(**{**row._mapping, "id": "later"})
        self.assertEqual(
            knowledge.classify([row, duplicate]),
            {row.id: "duplicate", "later": "active"},
        )
        unused = SimpleNamespace(id=None, source_ids=[])
        score = knowledge.scores([row] + [unused] * 32)[row.id]
        self.assertEqual(score["priority"], 0.25)

        # All visible x are multiples of 2. Two modulo functions disagree elsewhere.
        def ambiguous(i):
            target = {"family": "modulo", "pairs": [[2 * x, 1] for x in range(6)]}
            params = {"family": "modulo", "a": i, "b": 1, "k": 2}
            content = {**target, "solution": params}
            return SimpleNamespace(
                id=str(i),
                family="modulo",
                response=canonical(params),
                hits=12,
                checksum=digest(content),
                content=content,
                request={"target": target},
                archived=False,
                revoked=None,
            )

        self.assertEqual(
            knowledge.classify([ambiguous(1), ambiguous(2)]),
            {"1": "conflict", "2": "conflict"},
        )

    def test_checkpoint_validation_and_legacy(self):
        self.practice()
        self.archive(self.view()["facts"][0]["id"])
        data = transfer.snapshot(self.lab, "sample")
        broken = deepcopy(data)
        broken["study"]["memory"]["archived"] = []
        with self.assertRaises(ValueError):
            verify.validate(broken)
        del data["study"]["memory"]
        verify.validate(data)

    @unittest.skipUnless(
        all(shutil.which(x) for x in ("age", "age-keygen", "minisign", "zstd")),
        "Needs capsule tools",
    )
    def test_encrypted_archive_round_trip(self):
        sid = self.lab.schedule("fixture", 0)
        rehearsal.finish(self.lab)
        with self.lab.engine.begin() as db:
            example = knowledge.inspect(self.lab, db, sid)["facts"][0]["id"]
            knowledge.archive(self.lab, db, sid, example, True)
            before = knowledge.inspect(self.lab, db, sid)
        rehearsal.keys(self.root)
        destination = rehearsal.copy_study(self.lab, self.root, self.root / "copy")
        self.addCleanup(destination.engine.dispose)
        with destination.engine.connect() as db:
            self.assertEqual(before, knowledge.inspect(destination, db, sid))

    def test_frozen_and_running_missions(self):
        for rounds in (0, 1):
            sid = self.lab.schedule("mission" + str(rounds), 0, rounds)
            rehearsal.tick(self.lab)
            with self.lab.engine.connect() as db:
                self.assertFalse(knowledge.inspect(self.lab, db, sid)["editable"])
            self.lab.control(sid, "pause")
            with self.lab.engine.connect() as db:
                self.assertEqual(
                    knowledge.inspect(self.lab, db, sid)["editable"], not rounds
                )

    def test_namespaced_cache_and_benchmark(self):
        key = self.practice()
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(body)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps({"memories": calls[0]["memories"]}).encode()
                )

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        cfg = Policy(redis={"url": f"http://127.0.0.1:{server.server_port}/v1"})

        def post(_lab, _sid, url, body):
            import httpx

            return httpx.post(url, json=body, trust_env=False).json()

        with patch.object(router, "auxiliary", side_effect=post):
            router.index(self.lab, self.sid, key, cfg)
        with patch("genesis.policy.load", return_value=cfg):
            result = memory_benchmark.run(self.lab, "sample", "linear", 3, True)
        self.assertEqual(result["redis"]["hits"], 3)
        self.assertEqual(result["sql"]["hits"], 3)
        self.assertEqual(calls[1]["namespace"], {"eq": "genesis-" + self.sid})
        self.assertNotIn("hidden", str(calls))
        self.assertFalse(
            router.search_cache(lambda *_: calls[0], cfg.redis, "foreign", {})
        )
        self.archive(self.view()["facts"][0]["id"])
        with patch.object(router, "auxiliary") as mock:
            router.index(self.lab, self.sid, key, cfg)
            mock.assert_not_called()
        self.assertEqual(memory_benchmark.measure(lambda: 1 / 0, 10)["errors"], 3)
