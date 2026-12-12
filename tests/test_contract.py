"""Executable examples for the specification. No runtime dependencies."""

import json
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Contract(unittest.TestCase):
    def test_gate_examples(self):
        for row in json.loads((ROOT / "examples/gates.json").read_text()):
            with self.subTest(case=row["case"]):
                old, new = row["old"], row["new"]
                before, after = row["tokens"]
                promote = (
                    row["complete"]
                    and sum(new) >= max(sum(old) + 2, row["base"])
                    and all(y >= x - 1 for x, y in zip(old, new, strict=True))
                    and None not in (before, after)
                    and 4 * after <= 5 * before
                )
                self.assertEqual(promote, row["expected"])

    def test_defaults(self):
        config = tomllib.loads((ROOT / "examples/lab.toml").read_text())
        self.assertFalse(config["remote"]["enabled"])
        self.assertEqual(config["remote"]["max_cost_microusd_per_month"], 0)
        lab = config["lab"]
        self.assertEqual(lab["max_inflight"], 1)
        self.assertGreaterEqual(lab["max_local_calls"], lab["rounds"] * 84 + 48)
