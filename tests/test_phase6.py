import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa

from genesis import envelope, neural, transfer, verify
from genesis.cli import offline
from genesis.jobs import Lab, Profile
from genesis.memory import migrate
from genesis.policy import Policy


def local(cases=80):
    return Profile(
        model="primary", url="http://127.0.0.1:8888/v1", cases=cases, calls=500
    )


def configure(lab, profile):
    with lab.engine.begin() as db:
        lab.put(db, "profile", profile.model_dump())


def tick(lab):
    with lab.engine.begin() as db:
        db.execute(lab.jobs.update().values(due=0))
    lab.tick()


class LabTests(unittest.TestCase):
    def fresh(self):
        engine = sa.create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        migrate(engine)
        migrate(engine)
        return Lab(engine)

    def setUp(self):
        self.enterContext(patch("genesis.policy.load", return_value=Policy()))
        self.lab = self.fresh()
        self.other = self.fresh()
        self.origin = {"manifest": "test", "logical": "logical"}

    def study(self, rounds=1):
        configure(self.lab, Profile(model="offline-v1", calls=500))
        self.sid = self.lab.schedule("test", 0, rounds)
        with self.lab.engine.begin() as db:
            db.execute(self.lab.s.update().values(seed=bytes(32)))
        for _ in range(300):
            tick(self.lab)
            with self.lab.engine.connect() as db:
                if db.scalar(sa.select(self.lab.jobs.c.status)) == "completed":
                    return transfer.snapshot(self.lab, "test")
        self.fail("did not finish")

    def test_import_evolution(self):
        data = self.study()
        self.assertEqual(
            data["study"]["evolution"]["history"][0]["outcome"], "Promoted"
        )
        transfer.install(self.other, data, self.origin, False)
        self.assertEqual(self.other.evo.inspect(self.sid, True), {"verified": 2})
        self.assertEqual(self.other.replay("test"), self.lab.replay("test"))
        self.assertEqual(
            self.other.recall("test", "linear"), self.lab.recall("test", "linear")
        )
        self.assertEqual(
            self.other.evo.inspect(self.sid), self.lab.evo.inspect(self.sid)
        )
        with self.assertRaises(ValueError):
            self.other.control(self.sid, "resume")
        configure(self.other, Profile(model="offline-v1", calls=500))
        transfer.bind(self.other, "test")
        self.other.evo.extend(self.sid)
        tick(self.other)
        self.assertEqual(self.other.replay("test")["attempts"], 13)

    def test_destination_calibration(self):
        data = self.study()
        data["study"]["model"] = "primary"
        transfer.install(self.other, data, self.origin, False)
        configure(self.other, local())
        self.assertTrue(transfer.bind(self.other, "test")["calibration"])
        self.other.control(self.sid, "resume")
        # Missing token usage must fail calibration, even with otherwise equal scores.
        with patch.object(Profile, "solve", return_value=("{}", {})):
            for _ in range(48):
                tick(self.other)
        state = self.other.evo.inspect(self.sid)
        self.assertEqual(state["active"], 0)
        self.assertEqual(len(state["history"]), 3)
        self.assertEqual(state["events"][-1]["to"], 0)
        transfer.snapshot(self.other, "test")

    def test_history_and_tampering(self):
        self.study(2)
        if self.lab.evo.inspect(self.sid)["active"]:
            self.lab.evo.rollback(self.sid, 0)
        data = transfer.snapshot(self.lab, "test")
        for edit in [
            lambda d: d["attempts"][0].update(hits=99),
            lambda d: d["policies"][1].update(parents=[1]),
            lambda d: d["panels"][0]["results"][0].update(prompt="forged"),
            lambda d: d["memories"][0].update(checksum="invalid"),
            lambda d: d["problems"][0]["request"]["target"].update(extra="foreign"),
            lambda d: d["study"]["evolution"].update(active=42),
        ]:
            copy = deepcopy(data)
            edit(copy)
            with self.assertRaises((IndexError, ValueError)):
                transfer.install(self.other, copy, self.origin, False)
        with self.other.engine.connect() as db:
            self.assertIsNone(db.scalar(sa.select(self.other.s.c.id)))
        transfer.install(self.other, data, self.origin, False)

    def test_train_and_resume(self):
        configure(self.lab, local())
        with self.assertRaises(ValueError):
            self.lab.schedule("invalid", 0, mode="fixed", training=True)
        sid = self.lab.schedule("training", 0, mode="adaptive", training=True)
        with patch.object(
            Profile, "solve", return_value=("invalid text should disappear", {})
        ):
            for _ in range(80):
                tick(self.lab)
        state = neural.inspect(self.lab, sid)
        self.assertEqual([r["trained"] for r in state["runs"]], [32, 64])
        self.assertNotIn("weights", state["runs"][0])
        data = transfer.snapshot(self.lab, "training")
        self.assertNotIn("invalid text", str(data))
        self.assertNotIn("127.0.0.1", str(data))
        transfer.install(self.other, data, self.origin, False)
        self.assertTrue(neural.inspect(self.other, sid)["archived"])
        configure(self.other, local(96))
        transfer.bind(self.other, "training", True)
        self.other.control(sid, "resume")
        with patch.object(Profile, "solve", return_value=("{}", {})):
            for _ in range(16):
                tick(self.other)
        self.assertFalse(neural.inspect(self.other, sid)["archived"])
        neural.rollback(self.other, sid)
        self.assertFalse(neural.inspect(self.other, sid)["enabled"])
        transfer.snapshot(self.other, "training")
        data["learners"][0]["runs"][0]["weights"]["out"][0] += 1
        with self.assertRaises(ValueError):
            verify.validate(data)

    def test_learns_a_feature(self):
        rows = [
            ([int(i % 2 == 0), int(i % 2 == 1)] + [0] * 7 + [1], i % 2, 0.5)
            for i in range(48)
        ]
        state = neural.initial()
        neural.train(state, rows)
        self.assertEqual(state["active"], 1)
        self.assertLess(state["runs"][0]["brier"], 0.02)
        # Changing only holdout labels cannot alter fitted parameters.
        other = neural.initial()
        neural.train(other, rows[:32] + [(x, 1 - y, b) for x, y, b in rows[32:]])
        self.assertEqual(other["active"], 0)
        self.assertEqual(state["runs"][0]["weights"], other["runs"][0]["weights"])

    def test_revoked_and_unsettled(self):
        configure(self.lab, local())
        sid = self.lab.schedule("test", 0, mode="adaptive", training=True)
        with patch.object(
            Profile, "solve", side_effect=lambda text: (offline(text), {})
        ):
            tick(self.lab)
        with self.assertRaises(ValueError):
            transfer.snapshot(self.lab, "test")
        self.lab.control(sid, "pause")
        data = transfer.snapshot(self.lab, "test")
        self.lab.revoke("test", data["memories"][0]["id"])
        self.assertTrue(neural.inspect(self.lab, sid)["revoked"])
        with self.assertRaises(ValueError):
            transfer.snapshot(self.lab, "test")

    def test_archive_layout(self):
        valid = dict.fromkeys(
            envelope.FILES | {envelope.MANIFEST, envelope.SIGNATURE}, b"x"
        )
        self.assertEqual(envelope.unpack(envelope.pack(valid)), valid)
        for name in ("../escape", "extra", "/absolute"):
            with self.assertRaises(ValueError):
                envelope.unpack(envelope.pack({**valid, name: b"bad"}))
        with self.assertRaises(ValueError):
            envelope.parse(b'{"a":1,"a":2}')
        with self.assertRaises(ValueError):
            envelope.parse(b"x" * (envelope.ROW + 1))

    @unittest.skipUnless(
        all(shutil.which(cmd) for cmd in ("age", "age-keygen", "minisign", "zstd")),
        "Install age, minisign and zstd",
    )
    def test_encrypted_round_trip(self):
        data = self.study()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))

        def run(*argv):
            return subprocess.check_output(argv, stderr=subprocess.DEVNULL)

        key = root / "key"
        run("age-keygen", "-o", key)
        pub = root / "recipient"
        pub.write_bytes(run("age-keygen", "-y", key))
        for k in ("sender", "foreign"):
            run("minisign", "-G", "-W", "-s", root / k, "-p", root / (k + ".pub"))
        file = root / "test.genesis"
        logical = envelope.write(data, file, root / "sender", pub)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            transfer.restore(self.other, file, key, root / "foreign.pub", False)

        def load(dry_run=False):
            return transfer.restore(self.other, file, key, root / "sender.pub", dry_run)

        self.assertEqual(load(True)["logical"], logical)
        with self.other.engine.connect() as db:
            self.assertIsNone(db.scalar(sa.select(self.other.s.c.id)))
        self.assertEqual(load()["result"], "imported")
        self.assertEqual(load()["result"], "already imported")
        self.assertEqual(self.other.evo.inspect(self.sid, True), {"verified": 2})
        file.write_bytes(file.read_bytes()[:-20])
        with self.assertRaises(ValueError):
            load()
