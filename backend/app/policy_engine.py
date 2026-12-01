"""Deterministic policy evaluation over normalized, cited claims."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from .policy_config import Condition, PolicyBundle


def _compare(actual: Any, operator: str, expected: Any) -> bool:
    if operator == "exists":
        return actual is not None and actual != ""
    if operator == "in":
        return str(actual).casefold() in {str(item).casefold() for item in expected}
    if operator in {"equals", "not_equals"}:
        equal = str(actual).casefold() == str(expected).casefold() if not isinstance(expected, bool) else actual is expected
        return equal if operator == "equals" else not equal
    try:
        left, right = Decimal(str(actual)), Decimal(str(expected))
    except (InvalidOperation, TypeError):
        return False
    return {"gt": left > right, "gte": left >= right, "lt": left < right, "lte": left <= right}[operator]


def _matches(condition: Condition, fields: dict[str, list[dict]]) -> tuple[bool, list[str]]:
    if condition.operator in {"all", "any"}:
        results = [_matches(child, fields) for child in condition.conditions]
        matched = all(result[0] for result in results) if condition.operator == "all" else any(result[0] for result in results)
        return matched, list(dict.fromkeys(eid for _, ids in results for eid in ids))
    claims = fields.get(condition.field or "", [])
    matching = [claim for claim in claims if _compare(claim["value"], condition.operator, condition.value)]
    return bool(matching), list(dict.fromkeys(claim["evidence_id"] for claim in matching))


def evaluate(bundle: PolicyBundle, claims: list[dict]) -> list[dict]:
    fields: dict[str, list[dict]] = defaultdict(list)
    for claim in claims:
        fields[claim["field_name"]].append(claim)
    checks = []
    for rule in bundle.rules:
        matched, condition_ids = _matches(rule.condition, fields) if rule.condition else (True, [])
        missing = [field for field in rule.required_evidence if not fields.get(field)] if matched else []
        invalid = [field for field, expected in rule.required_values.items() if fields.get(field) and not any(_compare(claim["value"], "equals", expected) for claim in fields[field])] if matched else []
        cited = list(dict.fromkeys(condition_ids + [claim["evidence_id"] for field in rule.required_evidence for claim in fields.get(field, [])]))
        if not matched:
            status, action = "NOT_APPLICABLE", None
        elif missing:
            status, action = "PENDING", rule.on_missing
        elif invalid:
            status, action = "FAIL", rule.on_fail
        elif rule.on_match:
            status, action = "FAIL", rule.on_match
        else:
            status, action = "PASS", None
        checks.append({"policy": rule.key, "status": status, "action": action, "evidence_ids": cited,
            "missing_evidence": missing, "invalid_evidence": invalid,
            "inputs": {field: [claim["value"] for claim in fields.get(field, [])] for field in set(rule.required_evidence) | ({rule.condition.field} if rule.condition and rule.condition.field else set())},
            "explanation": f"Rule {rule.key}: {status.lower().replace('_', ' ')}."})
    return checks
