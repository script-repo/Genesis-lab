"""Persist a panel before dispatch and commit every scored observation once."""

import time
from fractions import Fraction

import sqlalchemy as sa

from . import evolution as ev
from .formula import FIELDS, digest
from .memory import uid


class Tournaments:
    def __init__(self, lab):
        self.lab = lab
        meta = sa.MetaData()
        self.states = sa.Table("evolution", meta, autoload_with=lab.engine)
        self.panels = sa.Table("panels", meta, autoload_with=lab.engine)

    def read(self, db, sid):
        return db.scalar(
            sa.select(self.states.c.state).where(self.states.c.study == sid)
        )

    def save(self, db, sid, state):
        db.execute(
            self.states.update().where(self.states.c.study == sid).values(state=state)
        )

    def current(self, sid, state):
        p = self.panels
        return sa.and_(p.c.study == sid, p.c.number == state["panel"])

    def fingerprints(self, db, sid):
        return {
            case["function_hash"]
            for data in db.scalars(
                sa.select(self.panels.c.data).where(self.panels.c.study == sid)
            )
            for case in data["cases"]
        }

    def start(self, db, sid, state):
        lab = self.lab
        study = db.execute(
            sa.select(lab.s).where(lab.s.c.id == sid).with_for_update()
        ).one()
        children = []
        if state["phase"] == "practice":
            sources = {f: lab.eligible(db, sid, f, 2) for f in FIELDS}

            def weakness(f):
                recent = lab.recent(db, sid, f)
                return (
                    Fraction(1 + sum(r["hits"] == 12 for r in recent), len(recent) + 2),
                    len(recent),
                    f,
                )

            children = ev.offspring(state, sorted(FIELDS, key=weakness), sources)
            state["phase"] = "tournament"
        state["panel"] += 1
        seen = self.fingerprints(db, sid)
        seen.update(
            db.scalars(sa.select(lab.p.c.fingerprint).where(lab.p.c.study == sid))
        )
        data = ev.panel(state, study.seed, seen, children)
        state["progress"] = [0, 24 * len(data["ids"])]
        state["contenders"] = data["ids"]
        db.execute(
            self.panels.insert().values(study=sid, number=state["panel"], data=data)
        )
        self.save(db, sid, state)
        return data

    def check(self, db, state, ids):
        lab = self.lab
        refs = []
        for pid in ids:
            p = state["population"][pid]
            if digest(p["genes"]) != p["hash"]:
                raise RuntimeError("Policy integrity failure")
            refs.extend(
                ex["id"] for gene in p["genes"].values() for ex in gene["examples"]
            )
        if refs and db.scalar(sa.select(lab.r.c.id).where(lab.r.c.example.in_(refs))):
            raise RuntimeError("Revoked evidence")

    def step(self, row, profile):
        sid = row.study
        lab = self.lab
        j = lab.jobs
        update = j.update().where(j.c.study == sid)
        with lab.engine.begin() as db:
            job = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).one()
            if job.status != "running":
                return
            state = self.read(db, sid)
            if (
                state["phase"] == "practice"
                and lab.total(db, sid) < 12 * state["round"]
            ):
                self.check(db, state, [state["active"]])
                return state["population"][state["active"]]["genes"], self.fingerprints(
                    db, sid
                )
            data = db.scalar(
                sa.select(self.panels.c.data).where(self.current(sid, state))
            )
            if (
                state["phase"] == "practice"
                or data is None
                or state.get("progress") is None
            ):
                data = self.start(db, sid, state)
            self.check(db, state, data["ids"])
            index = len(data["results"])
            pid, case, text = ev.request(state["population"], data, index)
            if time.time() >= job.deadline or job.calls >= profile.calls:
                return
            nonce = uid()
            db.execute(update.values(inflight=nonce, calls=j.c.calls + 1))
        start = time.monotonic()
        raw, usage = profile.solve(text)
        elapsed = time.monotonic() - start
        if not isinstance(raw, str):
            raise TypeError("Missing output")
        gene = state["population"][pid]["genes"][case.family]
        points = 8 if gene["extra"] else 6
        if not profile.url:
            # Controlled errors exercise acceptance paths, never evidence of learning.
            usage = {"completion_tokens": 32 + len(gene["examples"]) * 2}
            if (
                points == 6
                and not gene["examples"]
                and int(case.function_hash[:2], 16) < 128
            ):
                raw = "{}"
        if len(raw.encode()) > 1024 or "\x00" in raw:
            raw = "[invalid]"
        result = {
            "id": pid,
            "raw": raw,
            "hits": case.score(raw)[1],
            "usage": usage,
            "prompt": digest(text),
            "points": points,
            "seconds": round(elapsed, 4),
        }
        with lab.engine.begin() as db:
            job = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).one()
            if job.inflight != nonce:
                return
            self.check(db, state, data["ids"])
            data["results"].append(result)
            db.execute(
                self.panels.update().where(self.current(sid, state)).values(data=data)
            )
            state["progress"][0] += 1
            changes = {
                "due": time.time() + profile.interval,
                "inflight": None,
                "errors": 0,
                "message": "",
            }
            if state["progress"][0] == state["progress"][1]:
                if job.status == "cancelled":
                    data["discarded"] = True
                    db.execute(
                        self.panels.update()
                        .where(self.current(sid, state))
                        .values(data=data)
                    )
                    db.execute(update.values(**changes))
                    return
                summary = ev.adjudicate(data)
                state["history"].append(summary)
                state["active"] = summary["winner"]
                state["progress"] = None
                state["contenders"] = []
                if state.get("calibration"):
                    state["phase"] = state.pop("calibration")
                    active = state["active"]
                    base = summary["scores"]["0"]
                    candidate = summary["scores"][str(active)]
                    if active and (
                        candidate["passes"] < base["passes"]
                        or not candidate["tokens"]
                        or not base["tokens"]
                        or 4 * candidate["tokens"] > 5 * base["tokens"]
                    ):
                        state["events"].append(
                            {
                                "from": active,
                                "to": 0,
                                "at": time.time(),
                                "panel": state["panel"],
                            }
                        )
                        state["active"] = 0
                        changes["message"] = "Calibration failed · restored G0"
                    else:
                        changes["message"] = "Calibration passed"
                    changes["status"] = (
                        "completed" if state["phase"] == "complete" else "paused"
                    )
                elif data["audit"]:
                    state["phase"] = "complete"
                    changes["status"] = "completed"
                elif state["round"] >= state["rounds"]:
                    state["phase"] = "audit"
                else:
                    state["round"] += 1
                    state["phase"] = "practice"
            self.save(db, sid, state)
            db.execute(update.values(**changes))

    def inspect(self, sid, replay=False):
        with self.lab.engine.connect() as db:
            if replay:
                db.execute(
                    sa.select(self.lab.jobs.c.study)
                    .where(self.lab.jobs.c.study == sid)
                    .with_for_update()
                )
            state = self.read(db, sid)
            if state is None:
                return None
            if replay:
                if any(digest(p["genes"]) != p["hash"] for p in state["population"]):
                    raise ValueError("Genome mismatch")
                results = []
                for panel in db.scalars(
                    sa.select(self.panels.c.data)
                    .where(self.panels.c.study == sid)
                    .order_by(self.panels.c.number)
                ):
                    for i, row in enumerate(panel["results"]):
                        pid, case, text = ev.request(state["population"], panel, i)
                        if (pid, case.score(row["raw"])[1], digest(text)) != (
                            row["id"],
                            row["hits"],
                            row["prompt"],
                        ):
                            raise ValueError("Replay mismatch")
                    if len(panel["results"]) == 24 * len(
                        panel["ids"]
                    ) and not panel.get("discarded"):
                        results.append(ev.adjudicate(panel))
                if results != state["history"]:
                    raise ValueError("Decision mismatch")
                return {"verified": len(results)}
            state["diversity"] = ev.diversity(state["population"])
            for p in state["population"]:
                for gene in p["genes"].values():
                    gene["examples"] = [x["id"] for x in gene["examples"]]
            return state

    def rollback(self, sid, target):
        lab = self.lab
        with lab.engine.begin() as db:
            j = lab.jobs
            job = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).first()
            state = self.read(db, sid)
            if (
                not state
                or state.get("calibration")
                or job.inflight
                or job.status not in ("paused", "completed", "blocked", "exhausted")
            ):
                raise ValueError("Pause and wait for dispatch to finish")
            ancestor = state["active"]
            while ancestor and ancestor != target:
                ancestor = state["population"][ancestor]["parents"][0]
            if ancestor != target or target == state["active"]:
                raise ValueError("Select an active ancestor")
            self.check(db, state, [target])
            if db.scalar(
                sa.select(lab.p.c.id)
                .select_from(lab.p.outerjoin(lab.a))
                .where(lab.p.c.study == sid, lab.a.c.id.is_(None))
            ):
                raise ValueError("Finish pending practice before rollback")
            if state.get("progress"):
                data = db.scalar(
                    sa.select(self.panels.c.data).where(self.current(sid, state))
                )
                data["discarded"] = True
                db.execute(
                    self.panels.update()
                    .where(self.current(sid, state))
                    .values(data=data)
                )
                state["progress"] = None
                state["contenders"] = []
                if state["phase"] == "tournament":
                    state["phase"] = "practice"
            state["events"].append(
                {
                    "from": state["active"],
                    "to": target,
                    "at": time.time(),
                    "panel": state["panel"],
                }
            )
            state["active"] = target
            self.save(db, sid, state)

    def extend(self, sid):
        """Open one more round with the same ceiling. Never reset charged calls."""
        lab = self.lab
        j = lab.jobs
        with lab.engine.begin() as db:
            job = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).first()
            state = self.read(db, sid)
            if not state or job.status != "completed" or state["rounds"] >= 4:
                raise ValueError(
                    "Only completed studies under four rounds can continue"
                )
            if job.profile["calls"] - job.calls < 156:
                raise ValueError(
                    "Insufficient remaining calls for a new round and audit"
                )
            self.check(db, state, [state["active"]])
            state.update(
                phase="practice", round=state["round"] + 1, rounds=state["rounds"] + 1
            )
            self.save(db, sid, state)
            db.execute(
                j.update()
                .where(j.c.study == sid)
                .values(status="queued", deadline=None, due=time.time())
            )
