import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

spec = importlib.util.spec_from_file_location(
    "director_status", Path(__file__).resolve().parents[1] / "deploy/director/status.py"
)
director = importlib.util.module_from_spec(spec)
spec.loader.exec_module(director)


class DirectorTests(unittest.TestCase):
    def test_projection(self):
        sid = str(uuid4())
        job = {
            "study": sid,
            "status": "running",
            "workshop": True,
            "name": "PRIVATE",
            "message": "PRIVATE",
            "calls": 2,
            "profile": {"calls": 32, "model": "PRIVATE", "url": "PRIVATE"},
        }
        group = {"passes": 1, "total": 2, "raw": "PRIVATE"}
        data = {
            "/health": {"worker": "online", "database": "online"},
            "/api/state": {"settings": "PRIVATE", "jobs": [job]},
            "/api/curriculum/" + sid: {
                "selected": dict.fromkeys(("all", "checks", "shift"), group),
                "events": "PRIVATE",
            },
        }
        with patch.object(director, "fetch", side_effect=data.__getitem__):
            snap = director.snapshot()
            self.assertNotIn("PRIVATE", json.dumps(snap))
            self.assertEqual(
                snap["missions"][0]["selected_passes_attempts"]["shift"], [1, 2]
            )
            job["study"] = "../anything"
            self.assertFalse(director.snapshot()["available"])

    def test_offline_replaces_old_data(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(director.Path, "home", return_value=Path(temp)),
            patch.object(director, "fetch", side_effect=OSError("PRIVATE")),
            patch.object(director.sys, "argv", ["status.py"]),
        ):
            folder = Path(temp) / ".local/state/genesis-director"
            folder.mkdir(parents=True)
            file = folder / "status.json"
            file.write_text("PRIVATE")
            director.main()
            self.assertFalse(json.loads(file.read_text())["available"])
            self.assertNotIn("PRIVATE", file.read_text())
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
