"""Validated, declarative policy bundle loaded at startup."""
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class Condition(BaseModel):
    field: str = Field(min_length=1)
    operator: Literal["equals", "in", "gt", "gte"]
    value: Any
    currency: str | None = None


class PolicyRule(BaseModel):
    key: str = Field(min_length=1)
    condition: Condition | None = None
    required_evidence: list[str] = Field(default_factory=list)
    on_missing: Literal["MANUAL_REVIEW"] | None = None
    on_match: Literal["REJECT"] | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if not (self.on_missing or self.on_match):
            raise ValueError("A policy rule must define an action")
        if self.on_match and self.condition is None:
            raise ValueError("on_match requires a condition")
        return self


class PolicyBundle(BaseModel):
    policy_key: str = Field(min_length=1)
    version: int = Field(ge=1)
    rules: list[PolicyRule] = Field(min_length=1)
    content_hash: str = ""


def load_bundle(path: Path) -> PolicyBundle:
    raw = path.read_bytes()
    bundle = PolicyBundle.model_validate(json.loads(raw))
    keys = [rule.key for rule in bundle.rules]
    if len(keys) != len(set(keys)):
        raise ValueError("Policy rule keys must be unique")
    bundle.content_hash = hashlib.sha256(raw).hexdigest()
    return bundle
