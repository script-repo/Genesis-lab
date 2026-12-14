"""Pure, offline verification before a capsule can be installed."""

import re
from fractions import Fraction
from types import SimpleNamespace
from uuid import UUID

from . import curriculum, knowledge, neural, population, workshop
from . import evolution as ev
from .envelope import encode, require, sha
from .formula import DOMAIN, FIELDS, Case, canonical, digest, evaluate, parse, prompt


def fields(row, names):
    require(type(row) == dict and set(row) == set(names.split()))


def identifier(value):
    require(str(UUID(value)) == value)


def integer(value, low, high):
    require(type(value) == int and low <= value <= high)


def check_case(raw, seen):
    case = Case(**raw)
    truth = parse(canonical(case.truth), case.family)
    require(
        case.function_hash == digest([evaluate(truth, x) for x in DOMAIN])
        and case.function_hash not in seen
    )
    seen.add(case.function_hash)
    points = case.observations + case.extra + case.hidden
    require([len(case.observations), len(case.extra), len(case.hidden)] == [6, 2, 12])
    require(len({x for x, y in points}) == 20)
    for x, y in points:
        integer(x, -30, 30)
        require(type(y) == int and evaluate(truth, x) == y)
    return case


def score(case, raw, hits, usage):
    integer(hits, 0, 12)
    params, actual = (
        curriculum.score(case, raw) if isinstance(case, dict) else case.score(raw)
    )
    require(actual == hits and raw == canonical(params or {}))
    require(
        type(usage) == dict
        and usage.keys() <= {"prompt_tokens", "completion_tokens", "ms"}
    )
    for v in usage.values():
        integer(v, 0, 10**10)
    return params


def replay(data):
    s = data["study"]
    pop = data["policies"]
    if "curriculum" in s:
        return {
            "attempts": len(data["attempts"]),
            "passes": sum(a["hits"] == 12 for a in data["attempts"]),
            "active": None,
            "template": digest(
                [
                    [
                        workshop.render({"target": p["request"]["target"]}),
                        workshop.render(p["request"]),
                    ]
                    if p["request"].get("feedback") and s["curriculum"] == 2
                    else workshop.render(p["request"])
                    if s["curriculum"] == 2
                    else curriculum.render(p["request"])
                    for p in data["problems"]
                ]
            ),
            "selection": digest([p["request"]["lesson"] for p in data["problems"]]),
            "history": digest([a["hits"] for a in data["attempts"]]),
        }
    return {
        "attempts": len(data["attempts"]),
        "passes": sum(a["hits"] == 12 for a in data["attempts"]),
        "active": pop[s["evolution"]["active"]]["hash"] if pop else None,
        "template": digest([prompt({"family": f, "pairs": []}, []) for f in FIELDS]),
        "selection": digest([p["source_ids"] for p in data["problems"]]),
        "history": sha(encode(s["evolution"]["history"] if pop else [])),
    }


def lineage(data, examples, seen):
    pop = data["policies"]
    panels = data["panels"]
    events = data["events"]
    state = data["study"]["evolution"]
    if not state:
        require(state is None and not (pop or panels or events))
        return
    require(not data["learners"])
    fields(state, "rounds round phase panel active history")
    integer(state["rounds"], 1, 4)
    integer(state["round"], 1, state["rounds"])
    require(
        state["panel"] == len(panels)
        and state["phase"] in ("practice", "audit", "complete")
        and len(data["attempts"]) <= 12 * state["round"]
        and (
            state["phase"] == "practice" or len(data["attempts"]) == 12 * state["round"]
        )
    )
    integer(state["active"], 0, len(pop) - 1)
    integer(state["panel"], 0, len(panels))
    require(pop[0] == ev.initial(1)["population"][0])
    for index, policy in enumerate(pop):
        fields(policy, "genes parents change hash")
        require(
            policy["hash"] == digest(policy["genes"])
            and policy["genes"].keys() == FIELDS.keys()
        )
        if index:
            require(1 <= len(policy["parents"]) <= 2)
            for parent in policy["parents"]:
                integer(parent, 0, index - 1)
            require(
                re.fullmatch(
                    r"(linear|quadratic|modulo|absolute)( · (6 points|8 points|[012] examples?)| from G[0-9]+)",
                    policy["change"],
                )
            )
            original = pop[policy["parents"][0]]["genes"]
            require(sum(g != original[f] for f, g in policy["genes"].items()) == 1)
        for f, gene in policy["genes"].items():
            fields(gene, "extra examples")
            require(type(gene["extra"]) == bool and len(gene["examples"]) <= 2)
            for ex in gene["examples"]:
                require(ex == examples[ex["id"]] and ex["content"]["family"] == f)
    history = []
    active = 0
    next_child = 1
    last_event = 0
    for number, panel in enumerate(panels, 1):
        fields(
            panel,
            "cases ids parent children results round audit"
            + (" discarded" if "discarded" in panel else ""),
        )
        require(
            type(panel["audit"]) == bool
            and len(panel["cases"]) == 24
            and panel["parent"] == active
        )
        integer(panel["round"], 1, state["rounds"])
        if "discarded" in panel:
            require(panel["discarded"] is True)
        require(len(panel["results"]) <= 24 * len(panel["ids"]))
        children = panel["children"]
        if panel["audit"]:
            require(children == [])
        else:
            # Recreate the exact proposal using only practice available at this round.
            upto = 12 * panel["round"]
            require(len(data["attempts"]) >= upto)
            passed = {r["source"]: r for r in examples.values()}
            recent = {f: [] for f in FIELDS}
            sources = {f: [] for f in FIELDS}
            facts = []
            for p, a in zip(
                data["problems"][:upto], data["attempts"][:upto], strict=True
            ):
                f = p["case_data"]["family"]
                recent[f].insert(0, a["hits"] == 12)
                if a["hits"] == 12:
                    fact = passed[a["id"]]
                    facts.append(
                        SimpleNamespace(
                            **fact,
                            hits=12,
                            family=f,
                            archived=False,
                            revoked=None,
                            request=p["request"],
                            response=a["response"],
                        )
                    )
            states = knowledge.classify(facts)
            for r in facts:
                if "memory" not in data["study"] or states[r.id] == "active":
                    sources[r.family].insert(0, passed[r.source])

            def weakness(f, history=recent):
                outcomes = history[f][:10]
                return Fraction(1 + sum(outcomes), 2 + len(outcomes)), len(outcomes), f

            expected = {"active": active, "population": pop[:next_child]}
            require(
                children
                == ev.offspring(expected, sorted(FIELDS, key=weakness), sources)
            )
            require(
                encode(expected["population"])
                == encode(pop[: next_child + len(children)])
            )
        next_child += len(children)
        ids = panel["ids"]
        require(ids == list(dict.fromkeys([0, active, *children])))
        for i, raw in enumerate(panel["cases"]):
            require(check_case(raw, seen).family == tuple(FIELDS)[i % 4])
        for i, row in enumerate(panel["results"]):
            fields(row, "id raw hits usage prompt points seconds")
            pid, case, text = ev.request(pop, panel, i)
            require(
                row["id"] == pid
                and row["prompt"] == digest(text)
                and row["points"]
                == (8 if pop[pid]["genes"][case.family]["extra"] else 6)
            )
            require(
                type(row["seconds"]) in (float, int) and 0 <= row["seconds"] < 10**7
            )
            score(case, row["raw"], row["hits"], row["usage"])
        if not panel.get("discarded"):
            decision = ev.adjudicate(panel)
            history.append(decision)
            active = decision["winner"]
        while last_event < len(events) and events[last_event]["panel"] == number:
            event = events[last_event]
            fields(event, "panel from to at")
            require(event["from"] == active and type(event["at"]) in (int, float))
            integer(event["to"], 0, active - 1)
            while active and active != event["to"]:
                active = pop[active]["parents"][0]
            require(active == event["to"])
            last_event += 1
    require(
        next_child == len(pop)
        and last_event == len(events)
        and state["active"] == active
    )
    require(encode(history) == encode(state["history"]))


def verify_network(state, samples):
    fields(state, "version active enabled count runs events")
    integer(state["active"], 0, len(state["runs"]))
    require(state["version"] == 1 and type(state["enabled"]) == bool)
    integer(state["count"], 0, len(samples))
    require(state["enabled"] == (not state["events"]))
    if state["enabled"]:
        require(state["count"] == len(samples))
    active = 0
    require(
        len(state["runs"]) == len(range(neural.FIRST, state["count"] + 1, neural.STEP))
    )
    for i, run in enumerate(state["runs"], 1):
        fields(
            run,
            "number parent trained tested brier rule incumbent accepted weights checksum evidence",
        )
        n = neural.FIRST + (i - 1) * neural.STEP
        require(
            run["number"] == i
            and run["parent"] == active
            and run["evidence"] == digest(samples[:n])
        )
        require(digest(run["weights"]) == run["checksum"])
        # Replay the paired gate using archived weights, without retraining on import.
        net = run["weights"]
        fields(net, "hidden out")
        require(len(net["out"]) == 7 and len(net["hidden"]) == 6)
        for layer in [net["out"], *net["hidden"]]:
            require(
                len(layer) == (7 if layer is net["out"] else 10)
                and all(type(v) in (float, int) and abs(v) < 100 for v in layer)
            )
        expected = {"active": active, "runs": state["runs"][: i - 1]}
        neural.assess(expected, samples[:n], net)
        computed = expected["runs"][-1]
        for key in ("brier", "rule", "incumbent"):
            require(abs(computed[key] - run[key]) < 1e-10)
            computed[key] = run[key]
        require(encode(computed) == encode(run))
        active = expected["active"]
    for event in state["events"]:
        fields(event, "from to count")
        require(event["from"] == active and event["count"] == state["count"])
        active = state["runs"][active - 1]["parent"] if active else 0
        require(event["to"] == active)
    require(state["active"] == active)


def validate(data):
    s = data["study"]
    fields(
        s,
        "id name model status evolution registry"
        + (" curriculum" if "curriculum" in s else "")
        + (" population" if "population" in s else "")
        + (" memory" if "memory" in s else ""),
    )
    identifier(s["id"])
    require(
        0 < len(s["name"]) <= 80 and type(s["name"]) == str and s["name"].isprintable()
    )
    require(
        re.fullmatch(r"[a-zA-Z0-9_.:+-][a-zA-Z0-9_./:+-]{0,299}", s["model"])
        and "://" not in s["model"]
    )
    require(s["status"] in ("paused", "completed", "cancelled", "exhausted", "cli"))
    require(
        data["problems"]
        and (s["status"] != "cli" or not (s["evolution"] or data["learners"]))
    )
    team = "population" in s
    course = "curriculum" in s
    if course:
        integer(s["curriculum"], 1, 2)
        require(
            not team
            and not data["learners"]
            and not data["memories"]
            and s["status"] != "cli"
            and not s["evolution"]
            and len(data["problems"]) <= 320
        )
    if team:
        block = s["population"]
        fields(block, "version decisions")
        integer(block["version"], 1, 1)
        require(
            type(block["decisions"]) is list
            and len(block["decisions"]) == len(data["problems"])
        )
        require(s["status"] != "cli" and not s["evolution"] and not data["learners"])
    events = []
    require(
        sorted(r["role"] for r in data["agents"])
        == sorted(population.ROLES if team else ["explorer", "solver"])
    )
    require(len({r["id"] for r in data["agents"]}) == len(data["agents"]))
    for agent in data["agents"]:
        fields(agent, "role id")
        identifier(agent["id"])
    seen = set()
    known = {}
    memories = {r["source"]: r for r in data["memories"]}
    samples = []
    counts = {f: [] for f in FIELDS}
    for i, (p, a) in enumerate(zip(data["problems"], data["attempts"], strict=True)):
        fields(p, "id sequence case_data request source_ids solver")
        fields(a, "id problem response hits usage")
        identifier(p["id"])
        identifier(a["id"])
        integer(p["sequence"], i, i)
        require(i == p["sequence"] and p["id"] == a["problem"])
        if course:
            token = p["case_data"]["function_hash"]
            require(
                type(token) == str
                and token not in seen
                and p["solver"] == "fixed"
                and p["source_ids"] == []
            )
            seen.add(token)
            if s["curriculum"] == 2:
                if i >= 2:
                    require(
                        token[:8]
                        == data["problems"][i % 2]["case_data"]["function_hash"][:8]
                    )
                workshop.validate(p, a, events)
                continue
            lesson = curriculum.plan(events)
            generated = curriculum.draw(token, lesson["domain"], lesson["level"])
            require(encode(generated) == encode(p["case_data"]))
            require(
                encode({"target": generated["target"], "lesson": lesson})
                == encode(p["request"])
            )
            score(generated, a["response"], a["hits"], a["usage"])
            events.append({**lesson, "hits": a["hits"]})
            continue
        case = check_case(p["case_data"], seen)
        refs = p["source_ids"]
        require(len(refs) <= 2 and len(set(refs)) == len(refs))
        ex = [known[k]["content"] for k in refs]
        require(all(e["family"] == case.family for e in ex))
        request = p["request"]
        require(
            encode(request)
            == encode(
                {
                    "target": case.public(len(request["target"]["pairs"]) == 8),
                    "examples": ex,
                }
            )
        )
        params = score(case, a["response"], a["hits"], a["usage"])
        if team:
            plan = population.propose(events)
            require(
                p["solver"] == "fixed"
                and plan["family"] == case.family
                and len(refs) <= plan["limit"]
                and len(request["target"]["pairs"]) == plan["points"]
            )
            require(
                encode(population.pin(plan, request, refs))
                == encode(block["decisions"][i])
            )
            events.append(population.outcome(plan, request, a["response"], a["hits"]))
        if a["hits"] == 12:
            memory = memories[a["id"]]
            identifier(memory["id"])
            content = {**request["target"], "solution": params}
            require(
                encode(memory)
                == encode(
                    {
                        "id": memory["id"],
                        "source": a["id"],
                        "content": content,
                        "checksum": digest(content),
                    }
                )
            )
            known[memory["id"]] = memory
        require(p["solver"] in ("primary", "specialist", "fixed"))
        if p["solver"] == "primary":
            history = counts[case.family]
            samples.append(
                (
                    neural.features(request["target"]),
                    int(a["hits"] == 12),
                    (1 + sum(history)) / (2 + len(history)),
                )
            )
            history.append(a["hits"] == 12)
    require(len(known) == len(data["memories"]) and len(data["learners"]) <= 1)
    if "memory" in s:
        checkpoint = s["memory"]
        fields(checkpoint, "version archived digest")
        archived = checkpoint["archived"]
        require(
            type(archived) == list
            and len(set(archived)) == len(archived)
            and set(archived) <= known.keys()
        )
        require(not archived or s["evolution"] is None)
        require(encode(checkpoint) == encode(knowledge.checkpoint(data, archived)))
    if data["learners"]:
        verify_network(data["learners"][0], samples)
    lineage(data, known, seen)
    require(
        sorted(seen) == s["registry"] and encode(data["replay"]) == encode(replay(data))
    )
