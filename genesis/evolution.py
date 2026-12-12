"""Bounded, paired strategy selection for formula-v1."""

from copy import deepcopy
from dataclasses import asdict
from itertools import combinations

from .formula import FIELDS, Case, digest, generate, prompt


def policy(genes, parents, change):
    return {"genes": genes, "parents": parents, "change": change, "hash": digest(genes)}


def initial(rounds):
    root = policy(
        {f: {"extra": False, "examples": []} for f in FIELDS},
        [],
        "Six points, no examples",
    )
    return {
        "rounds": rounds,
        "round": 1,
        "active": 0,
        "phase": "practice",
        "population": [root],
        "history": [],
        "panel": 0,
        "events": [],
    }


def offspring(state, order, sources):
    """Keep the elite, mutate a specialist and recombine with a distinct branch."""
    population = state["population"]
    parent = state["active"]
    original = population[parent]["genes"]
    seen = {p["hash"] for p in population}
    children = []

    def offer(genes, parents, change):
        p = policy(genes, parents, change)
        if p["hash"] in seen:
            return False
        seen.add(p["hash"])
        children.append(len(population))
        population.append(p)
        return True

    options = []
    for f in order:
        for key, val in [
            ("extra", not original[f]["extra"]),
            ("examples", sources[f][:1]),
            ("examples", sources[f][:2]),
            ("examples", []),
        ]:
            genes = deepcopy(original)
            genes[f][key] = val
            if digest(genes) not in seen:
                label = (
                    ("8 points" if val else "6 points")
                    if key == "extra"
                    else ("1 example" if len(val) == 1 else f"{len(val)} examples")
                )
                options.append((genes, [parent], f"{f} · {label}"))
    if not options:
        # No verified examples and all measurement toggles tried is a valid null result.
        return []
    offer(*options[0])
    for donor in reversed(range(1, len(population) - 1)):
        if donor == parent:
            continue
        for f in order:
            genes = deepcopy(original)
            genes[f] = deepcopy(population[donor]["genes"][f])
            if offer(genes, [parent, donor], f"{f} from G{donor}"):
                return children
    # Prefer a different specialist when no novel crossover exists.
    first_family = next(f for f in order if options[0][0][f] != original[f])
    for option in sorted(
        options[1:], key=lambda item: item[0][first_family] != original[first_family]
    ):
        if offer(*option):
            break
    return children


def panel(state, seed, seen, children):
    audit = state["phase"] == "audit"
    ids = list(dict.fromkeys([0, state["active"], *children]))
    cases = []
    for i in range(24):
        case = generate(
            seed,
            "audit" if audit else "evaluation",
            state["panel"],
            i,
            seen,
            tuple(FIELDS)[i % 4],
        )
        seen.add(case.function_hash)
        cases.append(asdict(case))
    return {
        "cases": cases,
        "ids": ids,
        "parent": state["active"],
        "children": children,
        "results": [],
        "round": state["round"],
        "audit": audit,
    }


def request(population, panel, index):
    ids = panel["ids"]
    i, offset = divmod(index, len(ids))
    pid = ids[(i + offset) % len(ids)]
    case = Case(**panel["cases"][i])
    genes = population[pid]["genes"][case.family]
    text = prompt(
        case.public(genes["extra"]), [x["content"] for x in genes["examples"]]
    )
    return pid, case, text


def gate(base, old, new, before, after):
    if None in (before, after) or min(before, after) <= 0:
        return "Missing token usage"
    if sum(new) < base:
        return "Below baseline"
    if any(y < x - 1 for x, y in zip(old, new, strict=True)):
        return "Family regression"
    if sum(new) < sum(old) + 2:
        return "Gain below two cases"
    if 4 * after > 5 * before:
        return "Token cost exceeds 125%"
    return "Eligible"


def adjudicate(panel):
    if len(panel["results"]) != 24 * len(panel["ids"]):
        raise ValueError("Incomplete panel")
    scores = {}
    vectors = {}
    for pid in panel["ids"]:
        rows = [x for x in panel["results"] if x["id"] == pid]
        if len(rows) != 24:
            raise ValueError("Unpaired results")
        hits = [int(x["hits"] == 12) for x in rows]
        vectors[pid] = hits
        tokens = [x["usage"].get("completion_tokens") for x in rows]
        scores[str(pid)] = {
            "passes": sum(hits),
            "family": [sum(hits[i::4]) for i in range(4)],
            "tokens": sum(tokens)
            if all(type(x) == int and x > 0 for x in tokens)
            else None,
            "seconds": round(sum(x["seconds"] for x in rows), 3),
            "points": sum(x["points"] for x in rows),
        }
    parent = panel["parent"]
    base = scores["0"]
    old = scores[str(parent)]
    eligible = []
    for pid in panel["ids"]:
        result = scores[str(pid)]
        delta = [b - a for a, b in zip(vectors[parent], vectors[pid], strict=True)]
        result.update(wins=delta.count(1), losses=delta.count(-1))
        if pid in panel["children"]:
            result["reason"] = gate(
                base["passes"],
                old["family"],
                result["family"],
                old["tokens"],
                result["tokens"],
            )
            if result["reason"] == "Eligible":
                eligible.append((-result["passes"], result["tokens"], pid))
    winner = parent
    outcome = "Audit" if panel["audit"] else "Retained"
    if not panel["audit"]:
        if not panel["children"]:
            outcome = "No new candidates"
        if parent and (
            old["passes"] + 2 <= base["passes"]
            or any(
                x + 1 < y for x, y in zip(old["family"], base["family"], strict=True)
            )
        ):
            winner = 0
            outcome = "Regression rollback"
        elif eligible:
            winner = min(eligible)[2]
            outcome = "Promoted"
    for _, _, pid in eligible:
        scores[str(pid)]["reason"] = "Selected" if pid == winner else "Archived"
    return {
        "round": panel["round"],
        "parent": parent,
        "winner": winner,
        "outcome": outcome,
        "scores": scores,
    }


def diversity(population):
    if len(population) < 2:
        return 0
    distances = []
    for x, y in combinations(population, 2):
        distances.append(
            sum(
                x["genes"][f][k] != y["genes"][f][k]
                for f in FIELDS
                for k in ("extra", "examples")
            )
            / 8
        )
    return round(sum(distances) / len(distances), 3)
