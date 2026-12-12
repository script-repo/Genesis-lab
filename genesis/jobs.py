"""One scheduled practice job per study. Each reservation consumes a call."""

import logging
import os
import time
from urllib.parse import urlsplit

import httpx
import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .cli import offline
from .evolution import initial
from .memory import Memory, uid
from .tournaments import Tournaments


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(default="", max_length=300)

    @field_validator("url")
    @classmethod
    def loopback(cls, url):
        if not url:
            return ""
        u = urlsplit(url)
        if (
            u.scheme != "http"
            or u.hostname not in ("127.0.0.1", "::1")
            or not u.port
            or u.username is not None
            or u.query
            or u.fragment
            or "\\" in url
            or "%" in url
            or not u.path.rstrip("/").endswith("/v1")
        ):
            raise ValueError("Use a loopback HTTP base URL with port and /v1")
        return url.rstrip("/")

    def models(self):
        if not self.url:
            return ["offline-v1"]
        with httpx.Client(trust_env=False, timeout=5) as client:
            data = client.get(self.url + "/models").raise_for_status().json()["data"]
            return [
                item["id"]
                for item in data
                if isinstance(item.get("id"), str) and item["id"] != "offline-v1"
            ]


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
        self.evo = Tournaments(self)
        self.jobs = sa.Table("missions", meta, autoload_with=db)
        self.runtime = sa.Table("runtime", meta, autoload_with=db)

    def put(self, db, key, value):
        db.execute(
            self.runtime.update().where(self.runtime.c.key == key).values(value=value)
        )

    def schedule(self, name, delay, rounds=0):
        with self.engine.begin() as db:
            profile = Profile.model_validate(
                db.scalar(
                    sa.select(self.runtime.c.value).where(
                        self.runtime.c.key == "profile"
                    )
                )
            )
            sid = uid()
            db.execute(self.s.insert().values(id=sid, name=name, seed=os.urandom(32)))
            for role in ("explorer", "solver"):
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
                )
            )
            if rounds:
                if not 1 <= rounds <= 4 or profile.calls < rounds * 108 + 48:
                    raise ValueError("Insufficient call limit")
                db.execute(
                    self.evo.states.insert().values(study=sid, state=initial(rounds))
                )
            return sid

    def control(self, sid, action):
        j = self.jobs
        with self.engine.begin() as db:
            row = db.execute(
                sa.select(j).where(j.c.study == sid).with_for_update()
            ).first()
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
            genes, exclude = None, None
            if evolving:
                practice = self.evo.step(row, profile)
                if practice is None:
                    return
                genes, exclude = practice
            key, text = self.prepare(
                row.name, profile.model, genes=genes, exclude=exclude
            )
            with self.engine.begin() as db:
                changed = db.execute(
                    update.where(
                        j.c.status == "running", j.c.deadline > time.time()
                    ).values(calls=j.c.calls + 1, inflight=key)
                )
                if not changed.rowcount:
                    return
            response, usage = profile.solve(text)
            self.finish(row.name, key, response, usage)
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            RuntimeError,
            httpx.HTTPError,
        ) as exc:
            with self.engine.begin() as db:
                changes = {
                    "errors": row.errors + 1,
                    "message": type(exc).__name__ + " · Check model and connection",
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
