import json
import unittest
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa

from genesis import evolution as ev
from genesis.formula import FIELDS
from genesis.jobs import Lab, Profile
from genesis.memory import migrate


class Selection(unittest.TestCase):
    def test_contract(self):
        fixtures = json.loads(
            (Path(__file__).parents[1] / "examples/gates.json").read_text()
        )
        for row in fixtures:
            with self.subTest(row["case"]):
                if row["complete"]:
                    result = ev.gate(
                        row["base"], row["old"], row["new"], *row["tokens"]
                    )
                    self.assertEqual(result == "Eligible", row["expected"])
                else:
                    with self.assertRaises(ValueError):
                        ev.adjudicate({"results": [], "ids": [0]})

    def test_crossover(self):
        state = ev.initial(2)
        empty = {f: [] for f in FIELDS}
        first = ev.offspring(state, list(FIELDS), empty)
        state["active"] = first[0]
        # Force a distinct first mutation, leaving a novel recombinant.
        second = ev.offspring(
            state, ["absolute", "linear", "quadratic", "modulo"], empty
        )
        pop = state["population"]
        self.assertEqual(pop[second[1]]["parents"], first)
        self.assertTrue(pop[second[1]]["genes"]["linear"]["extra"])
        self.assertTrue(pop[second[1]]["genes"]["quadratic"]["extra"])
        self.assertEqual(len({x["hash"] for x in pop}), len(pop))
        self.assertGreater(ev.diversity(pop), 0)

    def test_rollback_and_audit(self):
        panel = {
            "parent": 1,
            "ids": [0, 1],
            "round": 2,
            "children": [],
            "results": [],
            "audit": False,
        }
        for _ in range(24):
            for pid in [0, 1]:
                panel["results"].append(
                    {
                        "id": pid,
                        "hits": 12 if pid == 0 else 0,
                        "seconds": 1,
                        "points": 6,
                        "usage": {"completion_tokens": 5},
                    }
                )
        self.assertEqual(ev.adjudicate(panel)["outcome"], "Regression rollback")
        panel["audit"] = True
        self.assertEqual(ev.adjudicate(panel)["winner"], 1)


class Run(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        migrate(self.engine)
        self.lab = Lab(self.engine)
        with self.engine.begin() as db:
            self.lab.put(
                db, "profile", Profile(model="offline-v1", calls=500).model_dump()
            )
        self.sid = self.lab.schedule("lab", 0, 1)
        with self.engine.begin() as db:
            db.execute(self.lab.s.update().values(seed=bytes(32)))

    def tick(self):
        with self.engine.begin() as db:
            db.execute(self.lab.jobs.update().values(due=0))
        self.lab.tick()

    def finish(self):
        for _ in range(160):
            self.tick()
            with self.engine.connect() as db:
                if db.scalar(sa.select(self.lab.jobs.c.status)) == "completed":
                    return
        self.fail("run failed to finish")

    def test_full_replay_and_restore(self):
        self.finish()
        e = self.lab.evo
        state = e.inspect(self.sid)
        self.assertEqual(state["history"][0]["outcome"], "Promoted")
        self.assertEqual(state["phase"], "complete")
        self.assertEqual(e.inspect(self.sid, True), {"verified": 2})
        self.assertNotIn("hidden", str(state))
        self.assertNotIn("solution", str(state))
        self.assertEqual(self.lab.replay("lab")["attempts"], 12)
        with self.engine.connect() as db:
            self.assertEqual(len(e.fingerprints(db, self.sid)), 48)
        with self.assertRaises(ValueError):
            e.rollback(self.sid, 42)
        e.rollback(self.sid, 0)
        self.assertEqual(e.inspect(self.sid)["active"], 0)
        e.extend(self.sid)
        self.finish()
        self.assertEqual(e.inspect(self.sid, True)["verified"], 4)
        with self.engine.begin() as db:
            data = db.scalar(sa.select(e.panels.c.data).where(e.panels.c.number == 1))
            data["results"][0]["hits"] = 99
            db.execute(
                e.panels.update().where(e.panels.c.number == 1).values(data=data)
            )
        with self.assertRaises(ValueError):
            e.inspect(self.sid, True)

    def test_pending_panel_resume(self):
        for _ in range(12):
            self.tick()
        with (
            patch.object(Profile, "solve", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.tick()
        self.lab = Lab(self.engine)
        self.lab.control(self.sid, "pause")
        self.tick()
        state = self.lab.evo.inspect(self.sid)
        self.assertEqual(state["progress"], [0, 72])
        self.lab.control(self.sid, "resume")
        self.tick()
        self.assertEqual(self.lab.evo.inspect(self.sid)["progress"], [1, 72])
        with self.engine.connect() as db:
            self.assertEqual(db.scalar(sa.select(self.lab.jobs.c.calls)), 14)
