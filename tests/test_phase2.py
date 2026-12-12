import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import sqlalchemy as sa
from typer.testing import CliRunner

from genesis.cli import app, offline
from genesis.formula import canonical, evaluate, generate, parse, prompt
from genesis.memory import Memory, migrate


class Verifier(unittest.TestCase):
    def test_golden(self):
        for family, params, y in [
            ("linear", {"a": 2, "b": 1}, -5),
            ("quadratic", {"a": -1, "b": 3, "c": -1}, -19),
            ("absolute", {"a": 2, "b": -1, "k": 4}, 13),
            ("modulo", {"a": 2, "b": -1, "k": 4}, 1),
        ]:
            with self.subTest(family=family):
                self.assertEqual(evaluate({"family": family, **params}, -3), y)
                c = generate(bytes(32), "practice", 0, 0, set(), family)
                self.assertEqual(c.score(canonical(c.truth))[1], 12)
                self.assertEqual(
                    len({x for x, y in c.observations + c.extra + c.hidden}), 20
                )
                self.assertEqual(
                    c, generate(bytes(32), "practice", 0, 0, set(), family)
                )
                self.assertNotEqual(
                    c.function_hash,
                    generate(
                        bytes(32), "practice", 0, 0, {c.function_hash}, family
                    ).function_hash,
                )
                self.assertNotEqual(
                    c, generate(bytes(32), "audit", 0, 0, set(), family)
                )
                text = prompt(c.public(), [])
                self.assertEqual(
                    json.loads(text.split("remainder. ")[1]),
                    {
                        "examples": [],
                        "target": {"family": family, "pairs": c.observations},
                    },
                )
        self.assertEqual(
            generate(bytes(32), "practice", 0, 0, set(), "linear").observations,
            [[-10, -3], [-23, -16], [-21, -14], [6, 13], [-9, -2], [14, 21]],
        )

    def test_invalid(self):
        initial = '{"family":"linear","a":2,"b":1}'
        for raw in [
            initial + "!",
            initial[:-1] + ',"a":1}',
            initial[:-1] + ',"c":2}',
            "[]",
            "{}",
            " " * 1024 + initial,
            '{"family":"absolute","a":2,"b":1,"k":2}',
        ] + [
            initial.replace("2", s) for s in ("true", "null", "2.0", "0", "-10", "NaN")
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse(raw, "linear")


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.url = os.getenv("GENESIS_TEST_DB", f"sqlite:///{self.tmp.name}/lab.sqlite")
        self.engine = sa.create_engine(self.url)
        self.addCleanup(self.engine.dispose)
        migrate(self.engine)
        migrate(self.engine)
        self.m = Memory(self.engine)
        self.name = uuid4().hex
        self.ids = self.m.create(self.name)

    def answer(self, split="practice", fail=False):
        key, text = self.m.prepare(self.name, "fixture", "linear", split)
        raw = "garbage" if fail else offline(text)
        self.assertEqual(self.m.finish(self.name, key, raw), 0 if fail else 12)
        return key, text

    def test_restart(self):
        key, text = self.m.prepare(self.name, "fixture", "linear")
        self.engine.dispose()
        self.m = Memory(self.engine)
        self.assertEqual(self.m.create(self.name), self.ids)
        self.assertEqual(self.m.prepare(self.name, "fixture", "linear"), (key, text))
        self.answer()
        self.m.finish(self.name, key, offline(text))
        with self.assertRaises(ValueError):
            self.m.finish(self.name, key, "wrong")
        self.assertEqual(self.m.replay(self.name)["hits"], [12])
        with self.assertRaises(ValueError):
            self.m.prepare(self.name, "different")

    def test_recall(self):
        self.answer()
        for split in ("evaluation", "audit"):
            _, text = self.answer(split)
            self.assertNotIn("solution", text)
        for _ in range(11):
            self.answer(fail=True)
        data = self.m.recall(self.name, "linear", "explorer")
        self.assertEqual(len(data["recent"]), 10)
        self.assertEqual(data["recent"][0]["points"], 8)
        self.assertEqual(len(data["examples"]), 1)
        self.assertEqual(
            data["examples"], self.m.recall(self.name, "linear")["examples"]
        )
        self.assertEqual(self.m.recall(self.name, "absolute")["examples"], [])
        other = uuid4().hex
        self.m.create(other)
        self.assertFalse(self.m.recall(other, "linear")["examples"])
        example = data["examples"][0]["id"]
        with self.assertRaises(ValueError):
            self.m.revoke(other, example)
        self.m.revoke(self.name, example)
        self.assertFalse(self.m.recall(self.name, "linear")["examples"])
        self.assertEqual(self.m.replay(self.name)["passes"], 3)

    def test_rank_and_revoke(self):
        for _ in range(3):
            self.answer()
        rows = self.m.recall(self.name, "linear")
        self.assertEqual(
            [x["source"] for x in rows["examples"]],
            [x["attempt"] for x in rows["recent"][:2]],
        )
        key, text = self.m.prepare(self.name, "fixture", "linear")
        self.assertIn("solution", text)
        self.m.revoke(self.name, rows["examples"][0]["id"])
        with self.assertRaises(ValueError):
            self.m.finish(self.name, key, offline(text))

    def test_http(self):
        paths = []

        class Handler(BaseHTTPRequestHandler):
            def reply(self, obj):
                paths.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(canonical(obj).encode())

            def do_GET(self):
                self.reply({"data": [{"id": "stub"}]})

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                answer = offline(data["messages"][0]["content"])
                self.reply(
                    {
                        "choices": [{"message": {"content": answer}}],
                        "usage": {"completion_tokens": 10},
                    }
                )

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        config = Path(self.tmp.name) / "config.toml"
        config.write_text(
            Path("examples/lab.toml")
            .read_text()
            .replace("10100", str(server.server_port))
            .replace("REPLACE_WITH_DISCOVERED_ID", "stub")
        )
        with patch.dict(os.environ, GENESIS_DB_URL=self.url):
            result = CliRunner().invoke(
                app,
                [
                    "--config",
                    str(config),
                    "practice",
                    self.name,
                    "--live",
                    "--family",
                    "linear",
                ],
            )
            self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(
            paths, ["/inference/v1/models", "/inference/v1/chat/completions"]
        )
        self.assertEqual(self.m.replay(self.name)["passes"], 1)

    def test_similarity(self):
        self.answer()
        original = self.m.recall(self.name, "linear")["examples"][0]
        for _ in range(3):
            self.answer()
        results = self.m.similar(self.name, "linear", original["content"]["pairs"])
        self.assertEqual(results[0]["id"], original["id"])
        self.assertEqual(results[0]["mae"], 0)
        self.m.revoke(self.name, original["id"])
        self.assertGreater(
            self.m.similar(self.name, "linear", original["content"]["pairs"])[0]["mae"],
            0,
        )
        with self.assertRaises(ValueError):
            self.m.similar(self.name, "linear", [])
