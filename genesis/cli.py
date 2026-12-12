"""Local operator entry points. Offline solver consumes the same public prompt."""

import json
import os
import tomllib
from itertools import product
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import sqlalchemy as sa
import typer
from pydantic import BaseModel, Field

from .formula import FIELDS, WEIGHTS, canonical, evaluate
from .memory import Memory, migrate

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)


class Local(BaseModel):
    base_url: str
    model: str
    max_output_tokens: int = Field(ge=1, le=1024)
    timeout_seconds: int = Field(ge=1, le=300)
    temperature: float = Field(ge=0, le=0)


def offline(text):
    data = json.loads(text.split("remainder. ", 1)[1])["target"]
    f = data["family"]
    fields = FIELDS[f]
    for values in product(*(range(2, 8) if k == "k" else WEIGHTS for k in fields)):
        guess = {"family": f, **dict(zip(fields, values))}
        if all(evaluate(guess, x) == y for x, y in data["pairs"]):
            return canonical(guess)
    return "{}"


def emit(value):
    typer.echo(canonical(value))


@app.callback()
def setup(ctx: typer.Context, config: Path = Path("lab.toml")):
    try:
        settings = tomllib.loads(config.read_text()) if config.exists() else {}
        if not config.exists() and config != Path("lab.toml"):
            raise ValueError()
        url = os.environ.get(
            settings.get("lab", {}).get("database_env", "GENESIS_DB_URL")
        )
        if not url:
            raise ValueError()
        engine = sa.create_engine(url, hide_parameters=True)
        if engine.dialect.name not in ("postgresql", "sqlite"):
            raise ValueError()
    except (ValueError, OSError, TypeError, sa.exc.SQLAlchemyError):
        raise typer.BadParameter(
            "Check lab.toml and database environment variable"
        ) from None
    ctx.obj = (engine, settings)
    ctx.call_on_close(engine.dispose)


def guarded(fn):
    from functools import wraps

    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (
            sa.exc.SQLAlchemyError,
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
        ):
            typer.echo(
                "Database or local endpoint unavailable or incompatible", err=True
            )
            raise typer.Exit(3) from None
        except (ValueError, RuntimeError) as exc:
            typer.echo(
                str(exc)
                if type(exc) in (ValueError, RuntimeError)
                else "Invalid input",
                err=True,
            )
            raise typer.Exit(4) from None

    return call


def client(settings):
    cfg = Local(**settings["local"])
    u = urlsplit(cfg.base_url)
    if (
        u.scheme != "http"
        or u.hostname not in ("127.0.0.1", "::1")
        or u.username is not None
        or u.query
        or u.fragment
    ):
        raise ValueError("Only loopback HTTP inference is enabled")
    return cfg, httpx.Client(
        base_url=cfg.base_url.rstrip("/") + "/",
        timeout=cfg.timeout_seconds,
        trust_env=False,
        follow_redirects=False,
    )


@app.command()
@guarded
def doctor(ctx: typer.Context, offline_only: bool = False):
    engine, settings = ctx.obj
    with engine.connect() as db:
        db.execute(sa.text("select 1"))
    result = {"database": engine.dialect.name}
    if not offline_only:
        cfg, http = client(settings)
        with http:
            ids = [
                row["id"]
                for row in http.get("models").raise_for_status().json()["data"]
            ]
            result.update(models=ids, configured=cfg.model in ids)
    emit(result)


@app.command()
@guarded
def init(ctx: typer.Context):
    migrate(ctx.obj[0])
    emit({"schema": "004"})


@app.command()
@guarded
def create(ctx: typer.Context, name: str):
    emit(Memory(ctx.obj[0]).create(name))


@app.command()
@guarded
def practice(
    ctx: typer.Context,
    name: str,
    count: int = typer.Option(1, min=1, max=12),
    family: str | None = None,
    live: bool = False,
):
    """Use the offline fixture unless --live is explicitly supplied."""
    engine, settings = ctx.obj
    memory = Memory(engine)
    if live:
        cfg, http = client(settings)
        if count > settings["lab"]["max_local_calls"]:
            raise ValueError("Batch exceeds call limit")
        model = cfg.model
        if model == "offline-v1":
            raise ValueError("Reserved fixture ID")
    else:
        model = "offline-v1"
    try:
        if live and model not in [
            r["id"] for r in http.get("models").raise_for_status().json()["data"]
        ]:
            raise ValueError("Unknown local model")
        for _ in range(count):
            key, text = memory.prepare(name, model, family)
            usage = {}
            if live:
                data = (
                    http.post(
                        "chat/completions",
                        json={
                            "model": model,
                            "temperature": 0,
                            "max_tokens": cfg.max_output_tokens,
                            "messages": [{"role": "user", "content": text}],
                        },
                    )
                    .raise_for_status()
                    .json()
                )
                raw = data["choices"][0]["message"]["content"]
                usage = {
                    k: v
                    for k, v in (data.get("usage") or {}).items()
                    if k in ("prompt_tokens", "completion_tokens") and type(v) == int
                }
            else:
                raw = offline(text)
            emit(
                {
                    "problem": key,
                    "hits": memory.finish(name, key, raw, usage),
                    "model": model,
                }
            )
    finally:
        if live:
            http.close()


@app.command()
@guarded
def recall(ctx: typer.Context, name: str, family: str, role: str = "solver"):
    emit(Memory(ctx.obj[0]).recall(name, family, role))


@app.command()
@guarded
def revoke(ctx: typer.Context, name: str, example: str):
    Memory(ctx.obj[0]).revoke(name, example)
    emit({"revoked": example})


@app.command()
@guarded
def replay(ctx: typer.Context, name: str):
    emit(Memory(ctx.obj[0]).replay(name))


@app.command()
@guarded
def similar(ctx: typer.Context, name: str, family: str, pairs: str):
    """Find verified analogues using observed points supplied as a JSON array."""
    emit(Memory(ctx.obj[0]).similar(name, family, json.loads(pairs)))


@app.command()
@guarded
def acknowledge_meter(ctx: typer.Context, pool: str, verified: bool = False):
    """Release a meter block after reconciling reservations and correcting provider limits."""
    from .providers import METER_BLOCK

    if not verified:
        raise ValueError(
            "Reconcile provider usage and limits first, then pass --verified"
        )
    engine = ctx.obj[0]
    t = sa.Table("allowances", sa.MetaData(), autoload_with=engine)
    with engine.begin() as db:
        count = db.execute(
            t.update().where(t.c.pool == pool, t.c.until == METER_BLOCK).values(until=0)
        ).rowcount
    emit({"blocks_released": count})
