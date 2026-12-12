import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa

from genesis import rehearsal, release
from genesis.jobs import Profile


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = rehearsal.open_lab(self.root / "private.sqlite")
        self.addCleanup(self.lab.engine.dispose)

    def test_replay_redaction_and_failure(self):
        sid = self.lab.schedule("private title", 0, 1)
        with self.lab.engine.begin() as db:
            db.execute(self.lab.s.update().values(seed=bytes(32)))
        rehearsal.finish(self.lab)
        data = release.summary(self.lab, "private title")
        audit = data["audit"]
        self.assertEqual(audit["wins"] - audit["losses"], audit["delta"])
        self.assertEqual(
            data["splits"],
            {"practice": 12, "evaluation": 24, "audit": 24, "discarded": 0},
        )
        self.assertIsNone(data["tokens"]["prompt_tokens"])
        self.assertTrue(data["fixture"])
        release.save(data, self.root / "public")
        for path in (self.root / "public").iterdir():
            for secret in [
                "private title",
                "offline-v1",
                "hidden",
                "case_data",
                "127.0.0.1",
                "solution",
                "pairs",
                "seed",
            ]:
                self.assertNotIn(secret, path.read_text())
        with self.lab.engine.begin() as db:
            db.execute(self.lab.a.update().values(hits=11))
        bad = release.summary(self.lab, "private title")
        self.assertEqual(bad["study"], sid)
        self.assertNotEqual(bad["replay"], "verified")
        with self.assertRaises(ValueError):
            release.save(bad, self.root / "failed")
        self.assertNotIn("history", bad)

    def test_preflight_and_monitor(self):
        with self.assertRaises(ValueError):
            release.watch(self.lab, "trial", False)
        cfg = Profile(url="http://127.0.0.1:8888/v1", model="local", calls=400)
        with self.lab.engine.begin() as db:
            self.lab.put(db, "heartbeat", time.time())
            self.lab.put(db, "profile", cfg.model_dump())
        with (
            patch.object(Profile, "models", return_value=["local"]),
            patch("genesis.release.gpu", return_value=(700, 8192, "555")),
            patch("genesis.release.time.sleep", side_effect=InterruptedError),
            self.assertRaises(InterruptedError),
        ):
            release.watch(self.lab, "trial", False)
        with self.lab.engine.connect() as db:
            row = db.execute(sa.select(self.lab.jobs)).one()
            self.assertEqual(self.lab.evo.read(db, row.study)["rounds"], 3)
            self.assertIsNone(row.routing)
        self.lab.control(row.study, "pause")
        with patch("genesis.release.gpu", return_value=(700, 8192, "555")):
            result = release.watch(self.lab, "trial", True)
        self.assertEqual(result["telemetry"]["peak_first_gpu_mib"], 700)
        self.assertEqual(result["status"], "paused")
        self.assertIsNone(result["cold_ms"])

    def test_three_round_null_result_reaches_audit(self):
        with self.lab.engine.begin() as db:
            self.lab.put(
                db,
                "profile",
                Profile(
                    model="empty", url="http://127.0.0.1:9999/v1", calls=400
                ).model_dump(),
            )
        self.lab.schedule("no passes", 0, 3)
        with patch.object(
            Profile,
            "solve",
            return_value=("{}", {"prompt_tokens": 100, "completion_tokens": 2}),
        ):
            rehearsal.finish(self.lab)
        data = release.summary(self.lab, "no passes")
        self.assertEqual(data["history"][2]["outcome"], "No new candidates")
        self.assertEqual(data["audit"]["delta"], 0)
        self.assertEqual(
            data["tokens"]["completion_tokens"], 2 * data["local_responses"]
        )
        self.assertEqual(data["splits"]["audit"], 24)

    def test_comparison_fails_closed(self):
        source = self.root / "reference"
        source.write_text(
            json.dumps(
                {
                    "format": "genesis-report/1",
                    "replay": "verified",
                    "evidence_sha256": "other",
                }
            )
        )
        report = {
            "format": "genesis-report/1",
            "replay": "verified",
            "evidence_sha256": "expected",
        }
        release.compare(report, source)
        self.assertEqual(report["comparison"], "mismatch")

    @unittest.skipUnless(
        all(shutil.which(t) for t in ("age", "age-keygen", "minisign", "zstd")),
        "Requires capsule tools",
    )
    def test_rehearsal(self):
        out = self.root / "reports"
        result = rehearsal.rehearse(self.root, out)
        self.assertEqual(result["restored_rounds"], 4)
        self.assertTrue(result["rollback_checked"])
        for phase in ("original", "rollback"):
            restored = json.loads((out / phase / "restored/report.json").read_text())
            self.assertEqual(restored["comparison"], "matched")
            self.assertEqual(restored["mismatches"], 0)
