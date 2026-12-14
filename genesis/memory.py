"""Trusted local store. Model clients receive only the rendered prompt."""

import secrets
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import insert, select

from . import curriculum, knowledge, population, workshop
from .formula import FIELDS, Case, digest, evaluate, generate


def uid():
    return str(uuid4())


def migrate(engine):
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    with engine.begin() as db:
        if db.dialect.name == "postgresql":
            db.execute(sa.text("select pg_advisory_xact_lock(471192)"))
        config.attributes["connection"] = db
        command.upgrade(config, "head")


class Memory:
    def __init__(self, engine):
        self.engine = engine
        schema = sa.MetaData()
        schema.reflect(
            engine,
            only=[
                "studies",
                "agents",
                "problems",
                "attempts",
                "examples",
                "revocations",
                "missions",
                "evolution",
            ],
        )
        self.s, self.g, self.p, self.a, self.e, self.r = (
            schema.tables[t]
            for t in (
                "studies",
                "agents",
                "problems",
                "attempts",
                "examples",
                "revocations",
            )
        )

    def study(self, db, name):
        row = db.execute(
            select(self.s).where(self.s.c.name == name).with_for_update()
        ).first()
        if row is None:
            raise ValueError("unknown study")
        return row

    def create(self, name):
        if not name.strip() or len(name) > 80:
            raise ValueError("invalid study name")
        with self.engine.begin() as db:
            sid = db.scalar(select(self.s.c.id).where(self.s.c.name == name))
            if not sid:
                sid = uid()
                db.execute(
                    insert(self.s).values(
                        id=sid, name=name, seed=secrets.token_bytes(32)
                    )
                )
                for role in ("explorer", "solver"):
                    db.execute(insert(self.g).values(id=uid(), study=sid, role=role))
            return dict(
                db.execute(
                    select(self.g.c.role, self.g.c.id).where(self.g.c.study == sid)
                )
                .tuples()
                .all()
            )

    def eligible(self, db, sid, family, limit, *, adaptive=False):
        rows = knowledge.evidence(self, db, sid, family)
        states = knowledge.classify(rows)
        ranking = knowledge.scores(rows) if adaptive else {}
        records = []
        for row in reversed(rows):
            if states.get(row.id) != "active":
                continue
            record = {
                "id": row.id,
                "source": row.source,
                "checksum": row.checksum,
                "content": row.content,
            }
            if adaptive:
                record["priority"] = ranking[row.id]["priority"]
            records.append(record)
        if adaptive:
            records.sort(key=lambda record: -record["priority"])
        return records[:limit]

    def recent(self, db, sid, family):
        p, a = self.p, self.a
        q = (
            select(a.c.id, a.c.hits, p.c.request)
            .select_from(p.join(a))
            .where(p.c.study == sid, p.c.family == family, p.c.split == "practice")
            .order_by(p.c.sequence.desc())
            .limit(10)
        )
        return [
            {
                "attempt": x.id,
                "hits": x.hits,
                "points": len(x.request["target"]["pairs"]),
            }
            for x in db.execute(q)
        ]

    def recall(self, name, family, role="solver"):
        if family not in FIELDS:
            raise ValueError("unknown family")
        with self.engine.begin() as db:
            sid = self.study(db, name).id
            agent = db.scalar(
                select(self.g.c.id).where(self.g.c.study == sid, self.g.c.role == role)
            )
            if not agent:
                raise ValueError("unknown role")
            shared = knowledge.consolidate(knowledge.evidence(self, db, sid, family))
            return {
                "methods": shared["methods"],
                "agent": agent,
                "recent": self.recent(db, sid, family),
                "examples": self.eligible(db, sid, family, 2),
            }

    def revoke(self, name, example):
        with self.engine.begin() as db:
            sid = self.study(db, name).id
            q = (
                select(self.e.c.id)
                .select_from(self.p.join(self.a).join(self.e))
                .where(self.p.c.study == sid, self.e.c.id == example)
            )
            if not db.scalar(q):
                raise ValueError("unknown example")
            if not db.scalar(select(self.r.c.id).where(self.r.c.example == example)):
                db.execute(insert(self.r).values(id=uid(), example=example))

    def prepare(
        self, name, model_id, family=None, split="practice", *, genes=None, exclude=None
    ):
        """Commit observations before inference. Resume the identical pending request."""
        p, a = self.p, self.a
        with self.engine.begin() as db:
            study = self.study(db, name)
            sid = study.id
            if db.scalar(
                select(p.c.id)
                .where(p.c.study == sid, p.c.model_id != model_id)
                .limit(1)
            ):
                raise ValueError("Use a separate study for a different model")
            jobs = self.s.metadata.tables["missions"]
            team, course = db.execute(
                select(jobs.c.population, jobs.c.curriculum).where(jobs.c.study == sid)
            ).first() or (False, False)
            if (team or course) and (
                family is not None or genes is not None or split != "practice"
            ):
                raise ValueError("Scheduled mode owns practice selection")
            pending = db.execute(
                select(p)
                .select_from(p.outerjoin(a))
                .where(p.c.study == sid, a.c.id.is_(None))
            ).first()
            if course:
                jobs_row = db.execute(
                    select(jobs.c.profile, jobs.c.status, jobs.c.workshop).where(
                        jobs.c.study == sid
                    )
                ).one()
                if (
                    jobs_row.profile["model"] != model_id
                    or jobs_row.status != "running"
                ):
                    raise ValueError("Use the scheduled curriculum worker")
                return (workshop if jobs_row.workshop else curriculum).lesson(
                    self, db, study, model_id, pending, uid
                )
            if pending:
                if (
                    pending.model_id != model_id
                    or pending.split != split
                    or family not in (None, pending.family)
                ):
                    raise ValueError(
                        "resume pending case with original model, split and family"
                    )
                if db.scalar(
                    select(self.r.c.id).where(self.r.c.example.in_(pending.source_ids))
                ):
                    raise ValueError("revoked pending evidence, start a fresh study")
                request = pending.request
                plan = pending.delegation
                if team and (
                    not plan
                    or plan
                    != population.pin(
                        population.propose(population.history(self, db, sid)),
                        request,
                        pending.source_ids,
                    )
                ):
                    raise ValueError("Invalid population assignment")
                return pending.id, population.render(plan, request)
            seen = set(db.scalars(select(p.c.fingerprint).where(p.c.study == sid)))
            seq = len(seen)
            seen.update(exclude or ())
            plan = None
            if team:
                plan = population.propose(population.history(self, db, sid))
                family = plan["family"]
            if family is None:
                counts = {f: [0, 0] for f in FIELDS}
                for f, hits in db.execute(
                    select(p.c.family, a.c.hits)
                    .select_from(p.join(a))
                    .where(p.c.study == sid, p.c.split == "practice")
                ):
                    counts[f][0] += int(hits == 12)
                    counts[f][1] += 1

                def priority(f):
                    success, total = counts[f]
                    return (total > 0, (success + 1) / (total + 2), total, f)

                family = min(FIELDS, key=priority)
            case = generate(study.seed, split, 0, seq, seen, family)
            practice = split == "practice"
            if team:
                reveal = plan["points"] == 8
                examples = self.eligible(db, sid, family, plan["limit"], adaptive=True)
            elif genes is not None:
                reveal = genes[family]["extra"]
                examples = genes[family]["examples"]
            else:
                recent = self.recent(db, sid, family) if practice else []
                reveal = sum(x["hits"] < 12 and x["points"] == 6 for x in recent) >= 2
                examples = self.eligible(db, sid, family, 2) if practice else []
            request = {
                "target": case.public(reveal),
                "examples": [e["content"] for e in examples],
            }
            if team:
                plan = population.pin(plan, request, [e["id"] for e in examples])
            key = uid()
            db.execute(
                insert(p).values(
                    id=key,
                    study=sid,
                    sequence=seq,
                    split=split,
                    family=family,
                    fingerprint=case.function_hash,
                    case_data=asdict(case),
                    request=request,
                    delegation=plan,
                    source_ids=[e["id"] for e in examples],
                    model_id=model_id,
                )
            )
            return key, population.render(plan, request)

    def finish(self, name, key, raw, usage=None, *, on_scored=None):
        with self.engine.begin() as db:
            sid = self.study(db, name).id
            row = db.execute(
                select(self.p).where(self.p.c.study == sid, self.p.c.id == key)
            ).first()
            if not row:
                raise ValueError("unknown problem")
            if not isinstance(raw, str):
                raise TypeError("missing model output")
            if len(raw.encode()) > 1024:
                raw = "[oversized]"
            existing = db.execute(select(self.a).where(self.a.c.problem == key)).first()
            if existing:
                if existing.response != raw:
                    raise ValueError("conflicting response")
                return existing.hits
            if db.scalar(
                select(self.r.c.id).where(self.r.c.example.in_(row.source_ids))
            ):
                raise ValueError("source revoked")
            if "drafts" in row.request:
                result = workshop.record(self, db, row, raw, usage or {})
                if result is None:
                    return None
                raw, usage = result
            params, hits = (
                curriculum.score(row.case_data, raw)
                if row.split == "curriculum"
                else Case(**row.case_data).score(raw)
            )
            aid = uid()
            db.execute(
                insert(self.a).values(
                    id=aid, problem=key, response=raw, hits=hits, usage=usage or {}
                )
            )
            if hits == 12 and row.split == "practice":
                content = {**row.request["target"], "solution": params}
                db.execute(
                    insert(self.e).values(
                        id=uid(), source=aid, content=content, checksum=digest(content)
                    )
                )
            if on_scored is not None:
                on_scored(self, db, sid)
            return hits

    def replay(self, name):
        with self.engine.begin() as db:
            sid = self.study(db, name).id
            p, a = self.p, self.a
            scores = []
            for row in db.execute(
                select(p.c.case_data, p.c.split, a.c.response, a.c.hits)
                .select_from(p.join(a))
                .where(p.c.study == sid)
                .order_by(p.c.sequence)
            ):
                hits = (
                    curriculum.score(row.case_data, row.response)[1]
                    if row.split == "curriculum"
                    else Case(**row.case_data).score(row.response)[1]
                )
                if hits != row.hits:
                    raise ValueError("replay mismatch")
                scores.append(hits)
            return {"attempts": len(scores), "passes": scores.count(12), "hits": scores}

    def similar(self, name, family, pairs):
        """Operator search by mean absolute prediction error on supplied points."""
        if (
            family not in FIELDS
            or not isinstance(pairs, list)
            or not 1 <= len(pairs) <= 8
            or any(
                not isinstance(pair, list)
                or len(pair) != 2
                or any(type(v) != int for v in pair)
                or abs(pair[0]) > 30
                or abs(pair[1]) > 9000
                for pair in pairs
            )
        ):
            raise ValueError("Expected 1-8 integer [x,y] observations in formula-v1")
        with self.engine.begin() as db:
            sid = self.study(db, name).id
            rows = self.eligible(db, sid, family, None)
            for row in rows:
                params = row["content"]["solution"]
                row["mae"] = sum(abs(evaluate(params, x) - y) for x, y in pairs) / len(
                    pairs
                )
            return sorted(rows, key=lambda row: row["mae"])[:2]
