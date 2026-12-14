"""Transactional, local-only portability for one complete evidence graph."""

import os
import time

import sqlalchemy as sa

from . import curriculum, envelope, knowledge, neural, policy, verify
from .formula import Case, canonical
from .jobs import Profile


def typed(raw, case):
    return canonical(Case(**case).score(raw)[0] or {})


def snapshot(lab, name):
    p, a, e, j = lab.p, lab.a, lab.e, lab.jobs
    with lab.engine.begin() as db:
        if db.dialect.name == "postgresql":
            db.execute(sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        sid = lab.study(db, name).id
        job = db.execute(sa.select(j).where(j.c.study == sid).with_for_update()).first()
        state = lab.evo.read(db, sid)
        if state and state.get("calibration"):
            raise ValueError("Complete calibration first")
        if job and (
            job.status not in ("paused", "completed", "cancelled", "exhausted")
            or job.inflight
            or (state and state.get("progress"))
        ):
            raise ValueError("Pause between panels and drain pending work first")
        if neural.revoked(lab, db, sid):
            raise ValueError("Study has revoked evidence")
        for result in db.scalars(
            sa.select(lab.ledger.c.result)
            .join(p, lab.ledger.c.problem == p.c.id)
            .where(p.c.study == sid)
        ):
            if result["status"] == "uncertain":
                raise ValueError("Unsettled provider request")
        agents = [
            dict(r)
            for r in db.execute(
                sa.select(lab.g.c.id, lab.g.c.role)
                .where(lab.g.c.study == sid)
                .order_by(lab.g.c.id)
            ).mappings()
        ]
        problems = []
        attempts = []
        memories = []
        registry = set()
        model = job.profile["model"] if job else None
        course = bool(job and job.curriculum)
        delegations = []
        for row in db.execute(
            sa.select(p).where(p.c.study == sid).order_by(p.c.sequence)
        ):
            attempt = db.execute(sa.select(a).where(a.c.problem == row.id)).first()
            model = model or row.model_id
            if (
                not attempt
                or row.split != ("curriculum" if course else "practice")
                or row.model_id != model
                or row.fingerprint != row.case_data["function_hash"]
            ):
                raise ValueError("Incomplete or incompatible practice evidence")
            if job and job.population:
                delegations.append(row.delegation)
            registry.add(row.fingerprint)
            solver = (
                "specialist" if row.plan and row.plan["model"] != model else "primary"
            )
            if not row.plan:
                solver = "fixed"
            problems.append(
                {
                    "id": row.id,
                    "sequence": row.sequence,
                    "case_data": row.case_data,
                    "request": row.request,
                    "source_ids": row.source_ids,
                    "solver": solver,
                }
            )
            attempts.append(
                {
                    "id": attempt.id,
                    "problem": row.id,
                    "response": canonical(
                        curriculum.score(row.case_data, attempt.response)[0] or {}
                    )
                    if course
                    else typed(attempt.response, row.case_data),
                    "hits": attempt.hits,
                    "usage": attempt.usage,
                }
            )
            memories.extend(
                dict(r)
                for r in db.execute(
                    sa.select(e.c.id, e.c.source, e.c.content, e.c.checksum).where(
                        e.c.source == attempt.id
                    )
                ).mappings()
            )
        if not problems:
            raise ValueError("No completed practice to transfer")
        panels = []
        t = lab.evo.panels
        for panel in db.scalars(
            sa.select(t.c.data).where(t.c.study == sid).order_by(t.c.number)
        ):
            registry.update(c["function_hash"] for c in panel["cases"])
            for i, result in enumerate(panel["results"]):
                result["raw"] = typed(
                    result["raw"], panel["cases"][i // len(panel["ids"])]
                )
            panels.append(panel)
        learner = neural.read(lab, db, sid)
        data = {
            "agents": agents,
            "problems": problems,
            "attempts": attempts,
            "memories": memories,
            "panels": panels,
            "learners": [learner] if learner else [],
            "policies": state["population"] if state else [],
            "events": state["events"] if state else [],
            "study": {
                "id": sid,
                "name": name,
                "model": model,
                "status": job.status if job else "cli",
                "registry": sorted(registry),
                "evolution": {
                    k: state[k]
                    for k in ("rounds", "round", "phase", "panel", "active", "history")
                }
                if state
                else None,
            },
        }
        archived = db.scalars(
            sa.select(e.c.id)
            .select_from(p.join(a).join(e))
            .where(p.c.study == sid, e.c.archived.is_(True))
        ).all()
        if course:
            data["study"]["curriculum"] = 2 if job.workshop else 1
        if delegations:
            data["study"]["population"] = {"version": 1, "decisions": delegations}
        data["study"]["memory"] = knowledge.checkpoint(data, archived)
    data["replay"] = verify.replay(data)
    verify.validate(data)
    return data


def install(lab, data, origin, dry_run):
    verify.validate(data)
    s = data["study"]
    sid = s["id"]
    report = {
        "study": sid,
        "name": s["name"],
        "logical": origin["logical"],
        "attempts": len(data["attempts"]),
        "panels": len(data["panels"]),
        "mismatches": 0,
    }
    with lab.engine.begin() as db:
        prior = db.scalar(
            sa.select(lab.transfers.c.state).where(lab.transfers.c.study == sid)
        )
        if prior and prior["manifest"] == origin["manifest"]:
            return {**report, "result": "already imported"}
        if db.scalar(
            sa.select(lab.s.c.id).where(
                sa.or_(lab.s.c.id == sid, lab.s.c.name == s["name"])
            )
        ):
            raise ValueError("Study identity or name already exists")
        for table, section in (
            (lab.g, "agents"),
            (lab.p, "problems"),
            (lab.a, "attempts"),
            (lab.e, "memories"),
        ):
            ids = {r["id"] for r in data[section]}
            if len(ids) != len(data[section]) or db.scalar(
                sa.select(table.c.id).where(table.c.id.in_(ids)).limit(1)
            ):
                raise ValueError("Duplicate evidence identity")
        if dry_run:
            return {**report, "result": "verified"}
        db.execute(lab.s.insert().values(id=sid, name=s["name"], seed=os.urandom(32)))
        db.execute(lab.g.insert(), [{**g, "study": sid} for g in data["agents"]])
        counts = {}
        for row, attempt in zip(data["problems"], data["attempts"], strict=True):
            case = row["case_data"]
            values = {k: v for k, v in row.items() if k != "solver"}
            if data["learners"] and row["solver"] == "primary":
                history = counts.setdefault(case["family"], [])
                baseline = (1 + sum(history)) / (len(history) + 2)
                values["plan"] = {
                    "model": s["model"],
                    "reason": "imported",
                    "baseline": baseline,
                    "confidence": baseline,
                    "judges": [],
                }
                history.append(attempt["hits"] == 12)
            if row["solver"] == "specialist":
                values["plan"] = {
                    "model": "[archived specialist]",
                    "reason": "imported",
                    "confidence": 0.5,
                    "judges": [],
                }
            db.execute(
                lab.p.insert().values(
                    **values,
                    study=sid,
                    delegation=s["population"]["decisions"][row["sequence"]]
                    if "population" in s
                    else None,
                    family=case["family"],
                    model_id=s["model"],
                    split="curriculum" if "curriculum" in s else "practice",
                    fingerprint=case["function_hash"],
                )
            )
        db.execute(lab.a.insert(), data["attempts"])
        if data["memories"]:
            archived = set(s.get("memory", {}).get("archived", []))
            db.execute(
                lab.e.insert(),
                [{**m, "archived": m["id"] in archived} for m in data["memories"]],
            )
        if s["status"] != "cli":
            profile = Profile(model="offline-v1").model_dump()
            profile["model"] = s["model"]
            db.execute(
                lab.jobs.insert().values(
                    study=sid,
                    population="population" in s,
                    curriculum="curriculum" in s,
                    workshop=s.get("curriculum") == 2,
                    profile=profile,
                    status="paused",
                    calls=0,
                    errors=0,
                    due=0,
                    message="Imported · bind local settings before resuming",
                )
            )
        if s["evolution"]:
            state = {
                **s["evolution"],
                "population": data["policies"],
                "events": data["events"],
                "progress": None,
                "contenders": [],
            }
            db.execute(lab.evo.states.insert().values(study=sid, state=state))
            for i, panel in enumerate(data["panels"], 1):
                db.execute(
                    lab.evo.panels.insert().values(study=sid, number=i, data=panel)
                )
        if data["learners"]:
            db.execute(
                lab.learners.insert().values(study=sid, state=data["learners"][0])
            )
        db.execute(
            lab.transfers.insert().values(
                study=sid,
                state={**origin, "source_status": s["status"], "bound": False},
            )
        )
    return {**report, "result": "imported"}


def restore(lab, path, identity, trust, dry_run):
    data, origin = envelope.read(path, identity, trust)
    verify.identifier(origin["capsule"])
    return install(lab, data, origin, dry_run)


def bind(lab, name, training=False):
    """Apply destination-owned limits once. Never restore external access."""
    j, t = lab.jobs, lab.transfers
    with lab.engine.begin() as db:
        sid = lab.study(db, name).id
        job = db.execute(sa.select(j).where(j.c.study == sid).with_for_update()).first()
        origin = db.scalar(sa.select(t.c.state).where(t.c.study == sid))
        if not job or not origin or origin["bound"] or job.status != "paused":
            raise ValueError("Expected a newly imported paused mission")
        profile = Profile.model_validate(
            db.scalar(
                sa.select(lab.runtime.c.value).where(lab.runtime.c.key == "profile")
            )
        )
        if profile.model != job.profile["model"]:
            raise ValueError("Save matching primary model settings first")
        state = lab.evo.read(db, sid)
        learner = neural.read(lab, db, sid)
        routing = None
        if training:
            if (
                not learner
                or not learner["enabled"]
                or not profile.url
                or profile.cases < lab.total(db, sid) + 16
            ):
                raise ValueError(
                    "Need a live trainable checkpoint and 16 additional cases"
                )
            config = policy.load()
            if config.specialists and not set(config.specialists.values()).issubset(
                profile.models()
            ):
                raise ValueError("Unknown specialist")
            routing = config.pin("adaptive")
            origin.update(training=True, validate_after=learner["count"] + 16)
        status = "paused"
        if state and state["phase"] == "complete":
            status = "completed"
        if state and state["active"] and profile.url:
            if profile.calls < 48:
                raise ValueError("Allow 48 calls for calibration")
            state["calibration"] = state["phase"]
            state["phase"] = "audit"
            lab.evo.save(db, sid, state)
            status = "paused"
        db.execute(
            j.update()
            .where(j.c.study == sid)
            .values(
                profile=profile.model_dump(),
                routing=routing,
                status=status,
                message="",
                due=time.time(),
            )
        )
        db.execute(
            t.update().where(t.c.study == sid).values(state={**origin, "bound": True})
        )
    return {
        "study": sid,
        "status": status,
        "calibration": bool(state and state.get("calibration")),
    }
