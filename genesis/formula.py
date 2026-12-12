"""formula-v1. Keep the hidden panel inside the trusted evaluator."""

import hashlib
import hmac
import json
from dataclasses import dataclass

FIELDS = {"linear": "ab", "quadratic": "abc", "absolute": "abk", "modulo": "abk"}
DOMAIN = tuple(range(-30, 31))
WEIGHTS = tuple(i for i in range(-9, 10) if i)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def evaluate(params, x):
    a, b = params["a"], params["b"]
    match params["family"]:
        case "linear":
            return a * x + b
        case "quadratic":
            return a * x * x + b * x + params["c"]
        case "absolute":
            return a * abs(x - params["k"]) + b
        case "modulo":
            return a * (x % params["k"]) + b
        case _:
            raise ValueError("unknown family")


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def parse(raw, family):
    if not isinstance(raw, str) or len(raw) > 1024 or len(raw.encode()) > 1024:
        raise ValueError("invalid response size")
    try:
        p = json.loads(raw, object_pairs_hook=unique_keys)
    except RecursionError as e:
        raise ValueError("nested output") from e
    fields = FIELDS[family]
    if type(p) != dict or p.get("family") != family or set(p) != {"family", *fields}:
        raise ValueError("wrong schema")
    for key in fields:
        if type(p[key]) != int or p[key] not in (
            range(2, 8) if key == "k" else WEIGHTS
        ):
            raise ValueError("invalid coefficient")
    return p


@dataclass(frozen=True)
class Case:
    family: str
    function_hash: str
    observations: list
    extra: list
    hidden: list
    truth: dict

    def public(self, reveal=False):
        return {
            "family": self.family,
            "pairs": self.observations + (self.extra if reveal else []),
        }

    def score(self, raw):
        try:
            p = parse(raw, self.family)
        except ValueError:
            return None, 0
        return p, sum(evaluate(p, x) == y for x, y in self.hidden)


def generate(seed, split, round_no, index, seen, family=None):
    if (
        len(seed) != 32
        or split not in ("practice", "evaluation", "audit")
        or min(round_no, index) < 0
    ):
        raise ValueError("invalid generation coordinates")
    if family is not None and family not in FIELDS:
        raise ValueError("unknown family")
    for draw in range(1000):
        counter = 0

        def pick(items, draw=draw):
            nonlocal counter
            n = len(items)
            while True:
                msg = canonical(
                    ["formula-v1", split, round_no, index, draw, counter]
                ).encode()
                counter += 1
                value = int.from_bytes(hmac.digest(seed, msg, "sha256"))
                if value < (1 << 256) // n * n:
                    return items[value % n]

        name = family or pick(tuple(FIELDS))
        params = {
            "family": name,
            **{k: pick(range(2, 8) if k == "k" else WEIGHTS) for k in FIELDS[name]},
        }
        key = digest([evaluate(params, x) for x in DOMAIN])
        if key in seen:
            continue
        xs = list(DOMAIN)
        for i in range(len(xs) - 1, 0, -1):
            j = pick(range(i + 1))
            xs[i], xs[j] = xs[j], xs[i]
        points = [[x, evaluate(params, x)] for x in xs[:20]]
        return Case(name, key, points[:6], points[6:8], points[8:], params)
    raise RuntimeError("fresh cases exhausted")


def prompt(public, examples):
    family = public["family"]
    expression = {
        "linear": "a*x+b",
        "quadratic": "a*x*x+b*x+c",
        "absolute": "a*abs(x-k)+b",
        "modulo": "a*(x mod k)+b",
    }[family]
    return (
        f"Fit {expression} to target pairs. Return one JSON object only with family={family} "
        f"and integer keys {', '.join(FIELDS[family])}. a,b,c are nonzero from -9 to 9. "
        "k is 2 to 7. Modulo has nonnegative remainder. "
        + canonical({"examples": examples, "target": public})
    )
