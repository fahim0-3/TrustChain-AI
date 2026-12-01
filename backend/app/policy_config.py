"""Validated, declarative policy bundle loaded at startup."""
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class Condition(BaseModel):
    field: str | None = None
    operator: Literal["equals", "not_equals", "gt", "gte", "lt", "lte", "in", "exists", "all", "any"]
    value: Any = None
    currency: str | None = None
    conditions: list["Condition"] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_shape(self):
        if self.currency is not None and (self.operator not in {"gt", "gte", "lt", "lte", "equals", "not_equals"} or len(self.currency) != 3):
            raise ValueError("Currency is supported only for numeric comparisons with an ISO currency code")
        if self.operator in {"all", "any"}:
            if not self.conditions or self.field is not None:
                raise ValueError("all/any require child conditions and no field")
        elif not self.field or self.conditions:
            raise ValueError("Leaf conditions require a field and no children")
        if self.operator == "in" and not isinstance(self.value, list):
            raise ValueError("in requires a list value")
        return self


class PolicyRule(BaseModel):
    key: str = Field(min_length=1)
    condition: Condition | None = None
    required_evidence: list[str] = Field(default_factory=list)
    required_values: dict[str, Any] = Field(default_factory=dict)
    on_missing: Literal["MANUAL_REVIEW"] | None = None
    on_match: Literal["REJECT"] | None = None
    on_fail: Literal["REJECT", "MANUAL_REVIEW"] | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if not (self.on_missing or self.on_match or self.on_fail):
            raise ValueError("A policy rule must define an action")
        if self.on_match and self.condition is None:
            raise ValueError("on_match requires a condition")
        if set(self.required_values) - set(self.required_evidence):
            raise ValueError("required_values must refer to required_evidence")
        return self


class PolicyBundle(BaseModel):
    policy_key: str = Field(min_length=1)
    version: int = Field(ge=1)
    rules: list[PolicyRule] = Field(min_length=1)
    active_from: date | None = None
    active_to: date | None = None
    content_hash: str = ""

    @model_validator(mode="after")
    def validate_period(self):
        if self.active_from and self.active_to and self.active_to < self.active_from:
            raise ValueError("Policy active_to must not precede active_from")
        return self


def load_bundle(path: Path) -> PolicyBundle:
    raw = path.read_bytes()
    bundle = PolicyBundle.model_validate(json.loads(raw))
    keys = [rule.key for rule in bundle.rules]
    if len(keys) != len(set(keys)):
        raise ValueError("Policy rule keys must be unique")
    bundle.content_hash = hashlib.sha256(raw).hexdigest()
    return bundle


def resolve_bundle(directory: Path, effective_date: date, content_hash: str | None = None) -> PolicyBundle:
    bundles = [load_bundle(path) for path in sorted(directory.glob("*.json"))]
    if content_hash:
        pinned = [bundle for bundle in bundles if bundle.content_hash == content_hash]
        if not pinned:
            raise LookupError("Pinned policy bundle is not available")
        return pinned[0]
    candidates = [bundle for bundle in bundles
                  if (bundle.active_from is None or bundle.active_from <= effective_date)
                  and (bundle.active_to is None or effective_date <= bundle.active_to)]
    if not candidates:
        raise LookupError("No policy bundle is active for this case date")
    return max(candidates, key=lambda bundle: (bundle.active_from or date.min, bundle.version))
