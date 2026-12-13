import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa

from genesis import curriculum as c
from genesis import knowledge, rehearsal, release, transfer, verify
from genesis.cli import offline
from genesis.formula import digest
from genesis.jobs import Profile


class CourseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = rehearsal.open_lab(self.root / "lab.sqlite")
        self.addCleanup(self.lab.engine.dispose)
        self.sid = self.lab.schedule("fixture", 0, mode="curriculum")

    def events(self, lab=None):
        lab = lab or self.lab
        with lab.engine.connect() as db:
            return c.history(lab, db, self.sid)

    def settings(self, cases, calls):
        with self.lab.engine.begin() as db:
            self.lab.put(
                db,
                "profile",
                Profile(model="offline-v1", cases=cases, calls=calls).model_dump(),
            )

    def test_generation(self):
        for d in c.DOMAINS:
            for level in range(1, 4):
                for i in range(32):
                    case = c.draw(digest([d, level, i]), d, level)
                    req = {"target": case["target"], "lesson": {"strategy": None}}
                    text = c.render(req)
                    self.assertNotIn("hidden", text)
                    self.assertNotIn(case["function_hash"], text)
                    for hint in c.HINTS.values():
                        self.assertNotIn(hint, text)
                    self.assertEqual(c.score(case, offline(text))[1], 12)
                    self.assertEqual(
                        len(
                            {
                                str(x)
                                for x, y in case["hidden"] + case["target"]["pairs"]
                            }
                        ),
                        18,
                    )
                    for raw in (
                        "{}",
                        '{"steps":["reverse","reverse"]}',
                        '{"steps":false,"steps":[]}',
                        '{"steps":[{}]}',
                        "bad",
                    ):
                        self.assertEqual(c.score(case, raw), (None, 0))

    def test_progress(self):
        rehearsal.finish(self.lab)
        events = self.events()
        self.assertEqual(len(events), 12)
        self.assertEqual(sum(e["check"] for e in events), 3)
        self.assertEqual(sum(bool(e["source"]) for e in events), 3)
        for i, e in enumerate(events):
            if e["source"]:
                self.assertLessEqual(e["source"], i)
                donor = events[e["source"] - 1]
                self.assertNotEqual(donor["domain"], e["domain"])
                self.assertEqual(e["strategy"], donor["strategy"])
        self.assertEqual(c.plan(events)["level"], 2)
        self.assertEqual(self.lab.replay("fixture")["passes"], 12)
        with self.lab.engine.connect() as db:
            self.assertFalse(knowledge.evidence(self.lab, db, self.sid))
            self.assertEqual(db.scalar(sa.select(self.lab.jobs.c.calls)), 12)
        with self.assertRaises(ValueError):
            self.lab.extend_course(self.sid)
        self.settings(36, 42)
        self.lab.extend_course(self.sid)
        with self.assertRaises(ValueError):
            self.lab.extend_course(self.sid)
        rehearsal.finish(self.lab)
        self.assertEqual(self.events()[:12], events)
        self.assertEqual(self.events()[-1]["level"], 3)
        self.assertEqual(c.plan(self.events())["level"], 3)
        transfer.snapshot(self.lab, "fixture")

    def test_independent_checks(self):
        rows = []
        for i in range(24):
            e = c.plan(rows)
            rows.append(
                {
                    **e,
                    "hits": 0
                    if (i == 21 or e["domain"] == "lists" and not e["check"])
                    else 12,
                }
            )
        self.assertEqual([e["level"] for e in rows[12:15]], [2, 2, 1])
        self.assertEqual(c.plan(rows)["level"], 1)
        self.assertEqual(c.plan(rows + [dict(c.plan(rows), hits=12)])["level"], 3)

    def test_report(self):
        rehearsal.finish(self.lab)
        report = release.summary(self.lab, "fixture")
        self.assertEqual(report["curriculum"], c.report(self.events())["summary"])
        self.assertIn("| words | 1/1 | — | — | 1/1 | 0 |", release.markdown(report))
        self.assertNotIn("hidden", release.markdown(report))

    def test_diagnostics(self):
        with patch.object(Profile, "solve", return_value=("bad", {})):
            rehearsal.finish(self.lab)
        for row in c.report(self.events())["summary"]:
            self.assertEqual(row["invalid"], 4)
            self.assertEqual(row["levels"], [[0, 1], [0, 0], [0, 0]])
            self.assertEqual(row["reuse"], [0, 0])
        transfer.snapshot(self.lab, "fixture")

    def test_retry(self):
        calls = []

        def solve(profile, text):
            calls.append(text)
            if len(calls) == 1:
                raise OSError()
            return offline(text), {}

        with patch.object(Profile, "solve", solve):
            rehearsal.tick(self.lab)
            self.assertFalse(self.events())
            self.lab.control(self.sid, "pause")
            self.lab.control(self.sid, "resume")
            rehearsal.tick(self.lab)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(len(self.events()), 1)

    def test_reject_tamper(self):
        rehearsal.finish(self.lab)
        data = transfer.snapshot(self.lab, "fixture")
        for key in ["source", "strategy", "level", "check"]:
            altered = deepcopy(data)
            altered["problems"][4]["request"]["lesson"][key] = "bad"
            with self.assertRaises(ValueError):
                verify.validate(altered)
        data["problems"][2]["case_data"]["hidden"].clear()
        with self.assertRaises(ValueError):
            verify.validate(data)
        with self.assertRaises(ValueError):
            self.lab.schedule("bad", 0, 1, "curriculum")

    @unittest.skipUnless(
        shutil.which("age-keygen") and shutil.which("minisign"), "capsule tools"
    )
    def test_transfer(self):
        for _ in range(7):
            rehearsal.tick(self.lab)
        self.lab.control(self.sid, "pause")
        rehearsal.keys(self.root)
        dest = rehearsal.copy_study(self.lab, self.root, self.root / "copy")
        self.addCleanup(dest.engine.dispose)
        self.assertEqual(self.events(), self.events(dest))
        transfer.bind(dest, "fixture")
        dest.control(self.sid, "resume")
        rehearsal.finish(dest)
        self.assertEqual(
            c.plan(self.events()),
            {
                k: v
                for k, v in self.events(dest)[7].items()
                if k not in ("hits", "invalid")
            },
        )
        transfer.snapshot(dest, "fixture")
