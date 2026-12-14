"""One scheduled practice job per study. Each reservation consumes a call."""

import logging
import os
import time

import httpx
import sqlalchemy as sa
from pydantic import Field, model_validator

from . import neural, policy, population, providers, router, workshop
from .cli import offline
from .endpoint import Endpoint
from .evolution import initial
from .memory import Memory, uid
from .tournaments import Tournaments


class Profile(Endpoint):
    model: str = Field(min_length=1, max_length=300)
    cases: int = Field(default=12, ge=1, le=320)
    calls: int = Field(default=16, ge=1, le=500)
    minutes: int = Field(default=60, ge=1, le=1440)
    interval: int = Field(default=3, ge=1, le=3600)
    tokens: int = Field(default=256, ge=32, le=2048)

    @model_validator(mode="after")
    def check(self):
        if bool(self.url) == (self.model == "offline-v1") or self.calls < self.cases:
            raise ValueError("Invalid model or insufficient call limit")
        return self

    def solve(self, text):
        if not self.url:
            return offline(text), {}
        with httpx.Client(trust_env=False, timeout=120) as client:
            data = (
                client.post(
                    self.url + "/chat/completions",
                    json={
                        "model": self.model,
                        "temperature": 0,
                        "max_tokens": self.tokens,
                        "messages": [{"role": "user", "content": text}],
                    },
                )
                .raise_for_status()
                .json()
            )
        usage = {
            k: v
            for k, v in (data.get("usage") or {}).items()
            if k in ("prompt_tokens", "completion_tokens") and type(v) == int
        }
        return data["choices"][0]["message"]["content"], usage


def engine():
    return sa.create_engine(
        os.environ["GENESIS_DB_URL"], hide_parameters=True, pool_pre_ping=True
    )


class Lab(Memory):
    def __init__(self, db):
        super().__init__(db)
        meta = sa.MetaData()
        self.learners = sa.Table("learners", meta, autoload_with=db)
        self.transfers = sa.Table("transfers", meta, autoload_with=db)
        self.ledger = sa.Table("allowances", meta, autoload_with=db)
        self.evo = Tournaments(self)
        self.jobs = sa.Table("missions", meta, autoload_with=db)
        self.runtime = sa.Table("runtime", meta, autoload_with=db)

    def put(self, db, key, value):
        db.execute(
            self.runtime.update().where(self.runtime.c.key == key).values(value=value)
        )

    def schedule(
        self, name, delay, rounds=0, mode="fixed", training=False, *, expected=None
    ):
        with self.engine.begin() as db:
            profile = Profile.model_validate(
                db.scalar(
                    sa.select(self.runtime.c.value).where(
                        self.runtime.c.key == "profile"
                    )
                )
            )
            if expected is not None and profile != expected:
                raise ValueError("Settings changed during preflight")
            routing = None
            team = mode == "population"
            course = mode in ("curriculum", "workshop")
            if (course or team) and (rounds or training):
                raise ValueError("Choose plain practice without training")
            if not (course or team) and mode != "fixed":
                if mode not in ("adaptive", "hybrid") or rounds or not profile.url:
                    raise ValueError("Adaptive practice requires live inference")
                config = policy.load()
                if mode == "hybrid" and not config.pools:
                    raise ValueError("No providers configured")
                if config.specialists and not set(config.specialists.values()).issubset(
                    profile.models()
                ):
                    raise ValueError("Unknown specialist")
                routing = config.pin(mode)
            sid = uid()
            db.execute(self.s.insert().values(id=sid, name=name, seed=os.urandom(32)))
            for role in population.ROLES if team else ("explorer", "solver"):
                db.execute(self.g.insert().values(id=uid(), study=sid, role=role))
            db.execute(
                self.jobs.insert().values(
                    study=sid,
                    status="queued",
                    calls=0,
                    errors=0,
                    message="",
                    due=time.time() + delay * 60,
                    profile=profile.model_dump(),
                    routing=routing,
                    population=team,
                    curriculum=course,
                    workshop=mode == "workshop",
                )
            )
            if training:
                if mode != "adaptive" or profile.cases < neural.FIRST:
                    raise ValueError(
                        "Training needs adaptive practice and at least 48 cases"
                    )
                db.execute(
                    self.learners.insert().values(study=sid, state=neural.initial())
                )
            if rounds:
                if not 1 <= rounds <= 4 or profile.calls < rounds * 108 + 48:
                    raise ValueError("Insufficient call limit")
                db.execute(
                    self.evo.states.insert().values(study=sid, state=initial(rounds))
                )
            return sid

    def extend_course(self, sid):
        j = self.jobs
        with self.engine.begin() as db:
            job = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).first()
            profile = Profile.model_validate(
                db.scalar(
                    sa.select(self.runtime.c.value).where(
                        self.runtime.c.key == "profile"
                    )
                )
            )
            if (
                not job
                or not job.curriculum
                or job.status not in ("completed", "exhausted")
                or job.inflight
                or profile.model != job.profile["model"]
                or profile.url != job.profile["url"]
                or profile.cases <= self.total(db, sid)
                or profile.calls - job.calls < profile.cases - self.total(db, sid)
            ):
                raise ValueError("Check curriculum limits")
            db.execute(
                j.update()
                .where(j.c.study == sid)
                .values(
                    status="queued",
                    profile=profile.model_dump(),
                    deadline=None,
                    due=time.time(),
                    errors=0,
                    message="",
                )
            )

    def control(self, sid, action):
        j = self.jobs
        with self.engine.begin() as db:
            row = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).first()
            if action == "resume":
                origin = db.scalar(
                    sa.select(self.transfers.c.state).where(
                        self.transfers.c.study == sid
                    )
                )
                if origin and not origin["bound"]:
                    raise ValueError("Bind imported mission first")
            allowed = {
                "pause": ["running", "queued"],
                "resume": ["paused", "blocked"],
                "stop": ["queued", "running", "paused", "blocked"],
            }
            if not row or row.status not in allowed[action]:
                raise ValueError("invalid transition")
            status = {"pause": "paused", "resume": "queued", "stop": "cancelled"}[
                action
            ]
            db.execute(
                j.update()
                .where(j.c.study == sid)
                .values(status=status, message="", errors=0)
            )

    def total(self, db, sid):
        return db.scalar(
            sa.select(sa.func.count())
            .select_from(self.p.join(self.a))
            .where(self.p.c.study == sid)
        )

    def tick(self):
        now = time.time()
        j = self.jobs
        with self.engine.begin() as db:
            self.put(db, "heartbeat", now)
            # Only the advisory-lock holder can tick. Reconcile any interrupted dispatch.
            for old in db.execute(
                sa.select(j).where(j.c.inflight.is_not(None)).with_for_update()
            ).all():
                db.execute(
                    j.update()
                    .where(j.c.study == old.study)
                    .values(inflight=None, message="Recovered interrupted call")
                )
            row = db.execute(
                sa.select(j, self.s.c.name)
                .join(self.s, self.s.c.id == j.c.study)
                .where(j.c.status.in_(["queued", "running"]), j.c.due <= now)
                .order_by(j.c.due)
                .limit(1)
                .with_for_update()
            ).first()
            if not row:
                return
            profile = Profile(**row.profile)
            sid = row.study
            update = j.update().where(j.c.study == sid)
            evolving = self.evo.read(db, sid) is not None
            deadline = row.deadline or now + 60 * profile.minutes
            if not evolving and self.total(db, sid) >= profile.cases:
                db.execute(update.values(status="completed", message=""))
                return
            if now >= deadline or row.calls >= profile.calls:
                db.execute(
                    update.values(
                        status="exhausted", message="Time or call limit reached"
                    )
                )
                return
            db.execute(update.values(status="running", deadline=deadline))
        try:
            config = None
            plan = None
            if row.routing:
                config = policy.load()
                if (
                    evolving
                    or not profile.url
                    or row.routing != config.pin(row.routing["mode"])
                ):
                    raise RuntimeError("Routing policy changed")
            genes, exclude = None, None
            if evolving:
                practice = self.evo.step(row, profile)
                if practice is None:
                    return
                genes, exclude = practice
            key, text = self.prepare(
                row.name, profile.model, genes=genes, exclude=exclude
            )
            if config:
                plan, text = router.plan(self, sid, key, profile, config)
                profile = profile.model_copy(update={"model": plan["model"]})
            with self.engine.begin() as db:
                changed = db.execute(
                    update.where(
                        j.c.status == "running",
                        j.c.deadline > time.time(),
                        j.c.calls < profile.calls,
                    ).values(calls=j.c.calls + 1, inflight=key)
                )
                if not changed.rowcount:
                    return
            start = time.monotonic()
            if row.workshop:
                # Small JSON programs only. Reserve more output for a revision.
                cap = 192 if workshop.REVISION in text else 128
                profile = profile.model_copy(
                    update={"tokens": min(profile.tokens, cap)}
                )
            response, usage = profile.solve(text)
            usage = {**usage, "ms": round((time.monotonic() - start) * 1000)}
            hits = self.finish(
                row.name,
                key,
                response,
                usage,
                on_scored=neural.update if config else None,
            )
            if config and hits == 12:
                router.index(self, sid, key, config)
            elif config and row.routing["mode"] == "hybrid":
                providers.opinion(self, sid, key, config)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            RuntimeError,
            httpx.HTTPError,
        ) as exc:
            with self.engine.begin() as db:
                if (
                    config
                    and plan
                    and plan["model"] != row.profile["model"]
                    and isinstance(exc, httpx.HTTPError)
                ):
                    db.execute(
                        self.p.update()
                        .where(self.p.c.id == key)
                        .values(
                            plan={
                                **plan,
                                "model": row.profile["model"],
                                "reason": "specialist unavailable",
                            }
                        )
                    )
                changes = {
                    "errors": row.errors + 1,
                    "message": str(exc)
                    if isinstance(exc, RuntimeError)
                    and str(exc)
                    in {
                        "Routing policy changed",
                        "Insufficient context",
                        "Revoked example",
                    }
                    else type(exc).__name__ + " · Check model and connection",
                    "due": time.time() + 5,
                }
                if row.errors >= 2 or isinstance(exc, RuntimeError):
                    changes["status"] = "blocked"
                db.execute(update.where(j.c.status == "running").values(**changes))
                db.execute(update.values(inflight=None))
            return
        with self.engine.begin() as db:
            db.execute(
                update.values(
                    due=time.time() + profile.interval,
                    errors=0,
                    inflight=None,
                    message="",
                )
            )
            if not evolving and self.total(db, sid) >= profile.cases:
                db.execute(
                    update.where(j.c.status == "running").values(status="completed")
                )


def work():
    pool = engine()
    lab = Lab(pool)
    with pool.connect() as lock:
        pid = lock.execute(
            sa.text("select pg_backend_pid(), pg_try_advisory_lock(471193)")
        ).one()
        if not pid[1]:
            raise SystemExit("Another worker owns this database")
        lock.commit()
        while True:
            if lock.scalar(sa.text("select pg_backend_pid()")) != pid[0]:
                raise SystemExit("Lost lease")
            lock.commit()
            lab.tick()
            time.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    work()
