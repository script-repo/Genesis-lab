"""Operator-owned routing policy. Secrets are resolved only by the worker."""

import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .endpoint import Endpoint
from .formula import FIELDS, digest

BASES = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com",
    "mistral": "https://api.mistral.ai/v1",
    "groq": "https://api.groq.com/openai/v1",
    "cerebras": "https://api.cerebras.ai/v1",
    "jev": "https://api.typesafe.ai/v1",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Count = Annotated[int, Field(gt=0, le=10**12)]
Name = Annotated[str, Field(min_length=1, max_length=300, pattern=r"^\S+$")]


class Pool(Strict):
    id: Name
    provider: Name
    model: Name
    plan: Literal["free", "subscription", "metered"]
    api_authorized: bool
    hard_cap_confirmed: bool
    rpm: Count
    tpm: Count
    daily_requests: Count
    daily_tokens: Count
    weekly_requests: Count | None = None
    weekly_tokens: Count | None = None
    monthly_requests: Count
    monthly_tokens: Count
    reserve_tokens: int = Field(ge=0, le=10**12)
    input_bound: int = Field(ge=512, le=100000)
    output: int = Field(ge=32, le=2048)
    max_call_micro_usd: int = Field(default=0, ge=0, le=10**9)
    monthly_micro_usd: int = Field(default=0, ge=0, le=10**12)
    reset: Literal["daily", "weekly", "monthly"] = "monthly"

    @model_validator(mode="after")
    def check(self):
        if (
            self.provider not in BASES
            or not self.api_authorized
            or not self.hard_cap_confirmed
        ):
            raise ValueError("Unapproved provider")
        if (self.plan == "metered") != bool(
            self.max_call_micro_usd
        ) or self.monthly_micro_usd < self.max_call_micro_usd:
            raise ValueError("Check billing limits")
        return self


class Decision(Endpoint):
    engine: Literal["kev", "laya", "jev"]
    model: Name

    @model_validator(mode="after")
    def local(self):
        if not self.url:
            raise ValueError("Local endpoint required")
        return self


class Policy(Strict):
    context: int = Field(default=4096, ge=512, le=131072)
    specialists: dict[str, Name] = {}
    judges: list[Decision] = []
    influence: bool = False
    embeddings: Endpoint | None = None
    embedding_model: Name | None = None
    redis: Endpoint | None = None
    pools: list[Pool] = []
    min_failures: int = Field(default=2, ge=1, le=10)

    @model_validator(mode="after")
    def validate_registry(self):
        if (
            len({(j.engine, j.model) for j in self.judges}) != len(self.judges)
            or set(self.specialists) - FIELDS.keys()
            or len({p.id for p in self.pools}) != len(self.pools)
            or len({p.provider for p in self.pools}) != len(self.pools)
        ):
            raise ValueError("Invalid registry or duplicate allowance")
        if bool(self.embeddings) != bool(self.embedding_model) or any(
            e and not e.url for e in (self.embeddings, self.redis)
        ):
            raise ValueError("Missing memory endpoint or model")
        return self

    def pin(self, mode):
        return {"mode": mode, "digest": digest(self.model_dump())}


def load():
    path = Path("routing/local.toml")
    return (
        Policy.model_validate(tomllib.loads(path.read_text()))
        if path.exists()
        else Policy()
    )
