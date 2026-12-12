import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
import sqlalchemy as sa
from fastapi.testclient import TestClient

from genesis.jobs import Lab, Profile
from genesis.web import app


class Platform(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(
            patch.dict(
                os.environ, GENESIS_DB_URL=f"sqlite:///{directory.name}/test.sqlite"
            )
        )
        self.client = self.enterContext(TestClient(app))
        self.lab = app.state.lab

    def post(self, path, **data):
        return self.client.post(
            "/api/" + path, json=data, headers={"x-genesis": "local"}
        )

    def start(self, cases=1, calls=3, delay=0):
        self.assertEqual(
            self.post(
                "settings", model="offline-v1", cases=cases, calls=calls
            ).status_code,
            200,
        )
        return self.post("missions", name="sample", delay=delay).json()["id"]

    def job(self):
        return self.client.get("/api/state").json()["jobs"][0]

    def due(self, **values):
        with self.lab.engine.begin() as db:
            db.execute(self.lab.jobs.update().values(due=0, **values))

    def test_setup_and_bounds(self):
        self.assertIn("Mission Control", self.client.get("/").text)
        self.assertEqual(self.client.get("/health").json()["worker"], "stale")
        self.assertEqual(self.client.post("/api/settings", json={}).status_code, 403)
        self.assertEqual(
            self.client.post(
                "/api/models",
                headers={"x-genesis": "local", "origin": "https://example.org"},
                json={},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post("models", url="http://example.org:123/v1").status_code, 422
        )
        self.assertEqual(
            self.post("settings", model="offline-v1", calls=1, cases=5).status_code, 422
        )
        self.assertEqual(self.post("missions", name="first").status_code, 409)

    def test_delayed_pause_resume_and_stop(self):
        sid = self.start(2, 3, 60)
        self.lab.tick()
        self.assertEqual(self.job()["calls"], 0)
        self.post("missions/" + sid + "/pause")
        self.due()
        self.lab.tick()
        self.assertEqual(self.job()["status"], "paused")
        self.post("missions/" + sid + "/resume")
        self.lab.tick()
        self.assertEqual(self.job()["calls"], 1)
        self.post("missions/" + sid + "/stop")
        self.assertEqual(self.post("missions/" + sid + "/resume").status_code, 409)
        self.assertEqual(self.job()["status"], "cancelled")

    def test_restart_charges_interrupted_request(self):
        sid = self.start()
        with (
            patch.object(Profile, "solve", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.lab.tick()
        key = self.job()["inflight"]
        Lab(self.lab.engine).tick()
        self.assertEqual(self.job()["calls"], 2)
        self.assertEqual(self.job()["status"], "completed")
        self.assertEqual(len(self.client.get("/api/details/" + sid).json()), 1)
        with self.lab.engine.connect() as db:
            self.assertEqual(db.scalar(sa.select(self.lab.a.c.problem)), key)

    def test_exhaustion(self):
        self.start(1, 1)
        with patch.object(Profile, "solve", side_effect=httpx.ReadTimeout("test")):
            self.lab.tick()
        self.due()
        self.lab.tick()
        self.assertEqual(self.job()["status"], "exhausted")
        self.assertFalse(self.lab.replay("sample")["attempts"])

    def test_expired(self):
        self.start()
        self.due(deadline=1)
        self.lab.tick()
        self.assertEqual(self.job()["calls"], 0)
        self.assertEqual(self.job()["status"], "exhausted")

    def test_failures_block(self):
        self.start()
        with patch.object(Profile, "solve", side_effect=httpx.ReadTimeout("test")):
            for _ in range(4):
                self.due()
                self.lab.tick()
        self.assertEqual(self.job()["status"], "blocked")
        self.assertEqual(self.job()["calls"], 3)

    def test_evolution_api(self):
        self.post("settings", model="offline-v1", calls=156)
        self.assertEqual(self.post("missions", name="trial", rounds=2).status_code, 409)
        sid = self.post("missions", name="trial", rounds=1).json()["id"]
        path = "evolution/" + sid
        self.assertEqual(self.client.get("/api/" + path).json()["active"], 0)
        self.assertEqual(self.post(path + "/rollback/0").status_code, 409)
        self.assertEqual(self.post(path + "/extend").status_code, 409)
        self.assertEqual(
            self.client.get("/api/" + path + "?replay=true").json(), {"verified": 0}
        )
