"""Run repeatable offline comparisons without touching the configured database."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import rehearsal, transfer, workshop
from .jobs import Profile


def benchmark(cases=32, seeds=3):
    if not 1 <= seeds <= 20 or not 1 <= cases <= 250:
        raise ValueError("Use 1–20 seeds and 1–250 cases")
    events = []
    for seed in range(seeds):
        with TemporaryDirectory() as directory:
            lab = rehearsal.open_lab(Path(directory) / "trial.sqlite")
            try:
                with lab.engine.begin() as db:
                    lab.put(
                        db,
                        "profile",
                        Profile(
                            model="offline-v1", cases=cases, calls=2 * cases
                        ).model_dump(),
                    )
                sid = lab.schedule("benchmark", 0, mode="workshop")
                with lab.engine.begin() as db:
                    db.execute(
                        lab.s.update()
                        .where(lab.s.c.id == sid)
                        .values(seed=seed.to_bytes(32))
                    )
                rehearsal.finish(lab)
                transfer.snapshot(lab, "benchmark")
                with lab.engine.connect() as db:
                    events.extend(workshop.history(lab, db, sid))
            finally:
                lab.engine.dispose()
    report = workshop.report(events)
    return {
        "fixture": "offline-v1",
        "cases_per_seed": cases,
        "seeds": seeds,
        **{k: report[k] for k in ("all", "checks", "shift", "selected")},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=int, default=32)
    parser.add_argument("--seeds", type=int, default=3)
    print(json.dumps(benchmark(**vars(parser.parse_args())), indent=2))
