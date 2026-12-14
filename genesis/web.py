"""Loopback-only, single operator web application."""

import shutil
import subprocess
import time
from contextlib import asynccontextmanager
from typing import Literal

import httpx
import psutil
import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import curriculum, knowledge, neural, policy, population, providers, workshop
from .jobs import Endpoint, Lab, Profile, engine
from .memory import migrate


@asynccontextmanager
async def lifespan(app):
    db = engine()
    migrate(db)
    app.state.lab = Lab(db)
    yield
    db.dispose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method != "GET" and (
        request.headers.get("x-genesis") != "local"
        or request.headers.get("origin", str(request.base_url).rstrip("/"))
        != str(request.base_url).rstrip("/")
    ):
        return JSONResponse({"detail": "Local requests only"}, 403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'"
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def home():
    return FileResponse("ui/dashboard.html")


app.mount("/ui", StaticFiles(directory="ui"), name="ui")


def runtime(db, lab):
    return dict(db.execute(sa.select(lab.runtime)).tuples().all())


@app.get("/health")
def health():
    lab = app.state.lab
    with lab.engine.connect() as db:
        beat = runtime(db, lab)["heartbeat"]
    return {
        "database": "online",
        "worker": "online" if time.time() - beat < 140 else "stale",
        "version": "0.11.0",
    }


@app.post("/api/models")
def discover(endpoint: Endpoint):
    try:
        return endpoint.models()
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
        raise HTTPException(
            502, "Cannot read /models. Check the local server and base URL."
        ) from None


@app.post("/api/settings")
def save(profile: Profile):
    if profile.model not in discover(profile):
        raise HTTPException(409, "Discover models again")
    lab = app.state.lab
    with lab.engine.begin() as db:
        lab.put(db, "profile", profile.model_dump())
    return {"saved": True}


class Mission(BaseModel):
    training: bool = Field(default=False, strict=True)
    mode: Literal[
        "fixed", "adaptive", "hybrid", "population", "curriculum", "workshop"
    ] = "fixed"
    name: str = Field(
        min_length=1, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$"
    )
    rounds: int = Field(default=0, ge=0, le=4)
    delay: int = Field(default=0, ge=0, le=10080)


@app.post("/api/missions")
def create(m: Mission):
    try:
        return {
            "id": app.state.lab.schedule(
                m.name.strip(), m.delay, m.rounds, m.mode, m.training
            )
        }
    except sa.exc.IntegrityError:
        raise HTTPException(409, "Choose a unique study name") from None
    except (OSError, httpx.HTTPError, KeyError, TypeError, AttributeError, ValueError):
        if m.training:
            raise HTTPException(
                409, "Use adaptive local practice with 48+ cases and valid settings."
            ) from None
        if m.mode in ("curriculum", "workshop"):
            raise HTTPException(
                409, "Curriculum needs saved settings and zero tournament rounds."
            ) from None
        if m.mode == "population":
            raise HTTPException(
                409, "Population requires practice without tournament rounds."
            ) from None
        if m.mode != "fixed":
            raise HTTPException(
                409,
                "Check live practice settings, specialist IDs and routing/local.toml. Hybrid requires an approved pool.",
            ) from None
        raise HTTPException(
            409, "Save settings with a sufficient call limit first"
        ) from None


@app.post("/api/missions/{sid}/{action}")
def control(sid: str, action: Literal["pause", "resume", "stop"]):
    try:
        app.state.lab.control(sid, action)
    except ValueError:
        raise HTTPException(409, "Mission state changed. Refresh and retry.") from None
    return {"ok": True}


@app.get("/api/state")
def state():
    lab = app.state.lab
    with lab.engine.connect() as db:
        settings = runtime(db, lab)
        jobs = [
            dict(row)
            for row in db.execute(
                sa.select(lab.jobs, lab.s.c.name)
                .join(lab.s, lab.jobs.c.study == lab.s.c.id)
                .order_by(lab.s.c.created.desc())
            ).mappings()
        ]
    return {
        "settings": settings["profile"],
        "heartbeat": settings["heartbeat"],
        "jobs": jobs,
    }


@app.get("/api/details/{sid}")
def details(sid: str):
    lab = app.state.lab
    p, a, e, r = lab.p, lab.a, lab.e, lab.r
    with lab.engine.connect() as db:
        stmt = (
            sa.select(
                p.c.family,
                p.c.sequence,
                p.c.request,
                a.c.hits,
                a.c.created,
                a.c.usage,
                p.c.plan,
                lab.ledger.c.result.label("opinion"),
                e.c.id.label("example"),
                sa.case(
                    (sa.and_(r.c.id.is_(None), e.c.archived.is_(False)), e.c.content)
                ).label("verified"),
                r.c.id.label("revoked"),
            )
            .select_from(
                p.join(a)
                .outerjoin(e)
                .outerjoin(r)
                .outerjoin(lab.ledger, lab.ledger.c.problem == p.c.id)
            )
            .where(p.c.study == sid, p.c.split.in_(["practice", "curriculum"]))
            .order_by(p.c.sequence)
        )
        results = []
        for row in db.execute(stmt).mappings():
            result = dict(row)
            req = result.pop("request")
            if "drafts" in req:
                result["revised"] = len(req["drafts"]) == 2
            results.append(result)
        return results


@app.get("/api/resources")
def resources():
    ram = psutil.virtual_memory()
    gpu = None
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                timeout=2,
                text=True,
            )
            gpu = list(map(int, out.splitlines()[0].split(",")))
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
    return {
        "cpu": psutil.cpu_percent(interval=0.1),
        "ram": ram.percent,
        "gb": round(ram.total / 2**30, 1),
        "gpu": gpu,
        "free": round(shutil.disk_usage("/").free / 2**30, 1),
    }


@app.get("/api/evolution/{sid}")
def evolution(sid: str, replay: bool = False):
    try:
        return app.state.lab.evo.inspect(sid, replay)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@app.post("/api/evolution/{sid}/rollback/{target}")
def rollback(sid: str, target: int):
    try:
        app.state.lab.evo.rollback(sid, target)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from None
    return {"ok": True}


@app.post("/api/evolution/{sid}/extend")
def extend(sid: str):
    try:
        app.state.lab.evo.extend(sid)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from None
    return {"ok": True}


@app.get("/api/routing")
def routing():
    lab = app.state.lab
    try:
        config = policy.load()
    except (ValueError, OSError):
        raise HTTPException(
            409, "Check routing/local.toml and file permissions"
        ) from None
    now = time.time()
    with lab.engine.connect() as db:
        rows = providers.history(db, lab.ledger, now)
    return {
        "pools": [providers.window(pool, rows, now) for pool in config.pools],
        "specialists": config.specialists,
        "judges": [j.engine + "/" + j.model for j in config.judges],
        "context": config.context,
    }


@app.get("/api/learning/{sid}")
def learning(sid: str):
    return neural.inspect(app.state.lab, sid)


@app.post("/api/learning/{sid}/rollback")
def rollback_learning(sid: str):
    try:
        neural.rollback(app.state.lab, sid)
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@app.get("/api/curriculum/{sid}")
def curriculum_view(sid: str):
    lab = app.state.lab
    with lab.engine.connect() as db:
        if not db.scalar(
            sa.select(lab.jobs.c.curriculum).where(lab.jobs.c.study == sid)
        ):
            raise HTTPException(404, "Unknown curriculum")
        if db.scalar(sa.select(lab.jobs.c.workshop).where(lab.jobs.c.study == sid)):
            return workshop.report(workshop.history(lab, db, sid))
        return curriculum.report(curriculum.history(lab, db, sid))


@app.post("/api/curriculum/{sid}/extend")
def extend_course(sid: str):
    try:
        app.state.lab.extend_course(sid)
    except ValueError:
        raise HTTPException(
            409,
            "Save a higher total case target and enough total calls with the same model and URL. Finish the current run first.",
        ) from None
    return {"ok": True}


@app.get("/api/population/{sid}")
def population_view(sid: str):
    lab = app.state.lab
    with lab.engine.connect() as db:
        return population.inspect(lab, db, sid)


@app.get("/api/memory/{sid}")
def memory_view(sid: str):
    lab = app.state.lab
    with lab.engine.connect() as db:
        try:
            return knowledge.inspect(lab, db, sid)
        except ValueError:
            raise HTTPException(404, "Unknown study") from None


@app.post("/api/memory/{sid}/{example}/{action}")
def memory_action(sid: str, example: str, action: Literal["archive", "restore"]):
    lab = app.state.lab
    try:
        with lab.engine.begin() as db:
            knowledge.archive(lab, db, sid, example, action == "archive")
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"ok": True}
