"""Small closed interpreter. No imports from Genesis, external commands or model code."""

import json
import sys
from itertools import combinations, pairwise

OPS = {
    "signals": {
        "reverse": "reverse order",
        "left": "rotate left one",
        "double": "double all",
        "offset": "add three to all",
        "diff": "keep first then adjacent differences (current minus previous)",
        "sum": "running totals",
        "zig": "negate positions 2 and 4",
        "ramp": "add [0,1,2,3,4]",
        "flip": "negate all",
        "swap": "exchange first two",
    },
    "grids": {
        "turn": "rotate clockwise",
        "mirror": "reverse each row",
        "transpose": "transpose",
        "rows": "move top row to bottom",
        "columns": "move left column to right",
        "invert": "replace each digit d with 9-d",
        "diagonal": "increment main diagonal modulo 10",
        "center": "increment center modulo 10",
        "border": "increment outer ring modulo 10",
        "corners": "increment four corners modulo 10",
    },
}
ARMS = ("direct", "fixed", "search", "skills")


def run(x, steps):
    for op in steps:
        match op:
            case "reverse":
                x = x[::-1]
            case "left":
                x = x[1:] + x[:1]
            case "double":
                x = [2 * i for i in x]
            case "offset":
                x = [i + 3 for i in x]
            case "diff":
                x = [x[0]] + [v - u for u, v in pairwise(x)]
            case "sum":
                x = [sum(x[: i + 1]) for i in range(len(x))]
            case "zig":
                x = [-v if i % 2 else v for i, v in enumerate(x)]
            case "ramp":
                x = [i + v for i, v in enumerate(x)]
            case "flip":
                x = [-i for i in x]
            case "swap":
                x = [x[1], x[0], *x[2:]]
            case "turn":
                x = [x[i] for i in (6, 3, 0, 7, 4, 1, 8, 5, 2)]
            case "mirror":
                x = [x[i] for i in (2, 1, 0, 5, 4, 3, 8, 7, 6)]
            case "transpose":
                x = [x[i] for i in (0, 3, 6, 1, 4, 7, 2, 5, 8)]
            case "rows":
                x = x[3:] + x[:3]
            case "columns":
                x = [x[i] for i in (1, 2, 0, 4, 5, 3, 7, 8, 6)]
            case "invert":
                x = [9 - v for v in x]
            case "diagonal" | "center" | "border" | "corners":
                positions = {
                    "diagonal": (0, 4, 8),
                    "center": (4,),
                    "border": (0, 1, 2, 3, 5, 6, 7, 8),
                    "corners": (0, 2, 6, 8),
                }
                x = [(v + int(i in positions[op])) % 10 for i, v in enumerate(x)]
            case _:
                raise ValueError("Unknown tool")
    return x


def grade(pairs, steps):
    if not steps:
        return (0, -(10**9))
    predicted = [(run(x, steps), y) for x, y in pairs]
    return (
        sum(a == b for a, b in predicted),
        -sum(abs(u - v) for a, b in predicted for u, v in zip(a, b, strict=True)),
    )


def neighbors(steps, ops):
    for i, j in combinations(range(len(steps)), 2):
        alt = steps.copy()
        alt[i], alt[j] = alt[j], alt[i]
        yield alt
    for i in range(len(steps)):
        for op in ops:
            if op not in steps:
                yield [*steps[:i], op, *steps[i + 1 :]]


def solve(target, drafts, arm, skills):
    pairs = target["pairs"]
    ops = list(OPS[target["family"]])
    n = target["level"] + 2
    limit = {
        "direct": 1,
        "fixed": 11,
        "search": (48, 96, 160)[n - 3],
        "skills": (48, 96, 160)[n - 3],
    }[arm]
    pool = {}
    trace = []

    def test(steps, source):
        k = tuple(steps)
        if k in pool or len(pool) >= limit:
            return
        quality = grade(pairs, steps)
        if not pool or quality > max(pool.values()):
            trace.append(
                {
                    "steps": steps,
                    "matches": quality[0],
                    "distance": -quality[1] if steps else None,
                    "source": source,
                }
            )
        pool[k] = quality

    test(drafts[0], "model")
    if arm != "direct" and trace[-1]["matches"] < len(pairs):
        if arm == "fixed":
            for alt in neighbors(drafts[0], []):
                test(alt, "swap")
                if trace[-1]["matches"] == len(pairs):
                    break
        else:
            if len(drafts) > 1:
                test(drafts[1], "revision")
            if not any(drafts):
                test(ops[:n], "default")
            if arm == "skills" and trace[-1]["matches"] < len(pairs):
                for skill in skills:
                    prefix = skill["steps"]
                    chain = prefix + [
                        s for s in [*trace[-1]["steps"], *ops] if s not in prefix
                    ]
                    test(chain[:n], skill["id"])
                    if trace[-1]["matches"] == len(pairs):
                        break
            expanded = set()
            while len(pool) < limit and trace[-1]["matches"] < len(pairs):
                todo = [k for k in pool if k and k not in expanded]
                if not todo:
                    break
                parent = max(todo, key=pool.get)
                expanded.add(parent)
                for alt in neighbors(list(parent), ops):
                    test(alt, "edit")
                    if len(pool) >= limit or trace[-1]["matches"] == len(pairs):
                        break
    return {"trace": trace, "tested": len(pool)}


def compare(target, drafts, skills):
    return {arm: solve(target, drafts, arm, skills) for arm in ARMS}


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_AS, (128 << 20, 128 << 20))
    print(json.dumps(compare(**json.load(sys.stdin))))
