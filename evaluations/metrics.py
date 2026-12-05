"""Reusable, deterministic metrics for TrustChain's labeled evaluations."""
from __future__ import annotations

from collections import Counter
from math import ceil
from statistics import mean
from typing import Any


DECISIONS = ("APPROVE", "REJECT", "MANUAL_REVIEW")


def percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, ceil(quantile * len(ordered)) - 1)]


def classification_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    confusion = Counter((row["expected"], row["predicted"]) for row in rows)
    per_class: dict[str, dict[str, float | int]] = {}
    f1_values = []
    for label in DECISIONS:
        tp = confusion[(label, label)]
        fp = sum(confusion[(actual, label)] for actual in DECISIONS if actual != label)
        fn = sum(confusion[(label, predicted)] for predicted in DECISIONS if predicted != label)
        support = sum(confusion[(label, predicted)] for predicted in DECISIONS)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": round(precision, 4), "recall": round(recall, 4),
                            "f1": round(f1, 4), "support": support}
        f1_values.append(f1)

    negatives = [row for row in rows if row["expected"] != "APPROVE"]
    false_approvals = sum(row["predicted"] == "APPROVE" for row in negatives)
    return {
        "accuracy": round(sum(row["expected"] == row["predicted"] for row in rows) / len(rows), 4) if rows else 0.0,
        "macro_f1": round(mean(f1_values), 4) if f1_values else 0.0,
        "per_class": per_class,
        "confusion": {f"{actual}->{predicted}": count
                      for (actual, predicted), count in sorted(confusion.items())},
        "false_approval_count": false_approvals,
        "false_approval_rate": round(false_approvals / len(negatives), 4) if negatives else 0.0,
        "manual_review_rate": round(sum(row["predicted"] == "MANUAL_REVIEW" for row in rows) / len(rows), 4) if rows else 0.0,
    }


def extraction_metrics(gold_cases: list[dict[str, Any]], extract_text) -> dict[str, Any]:
    """Score the production extractor on deterministic rendered documents."""
    true_positive = false_positive = false_negative = exact_cases = 0
    field_counts: dict[str, Counter] = {}
    supported = {"amount", "payment_amount", "vendor", "invoice_id", "category", "date",
                 "manager_approval", "payment_status"}

    def fact_key(claim: dict[str, Any]) -> tuple[str, str, str | None]:
        value = claim.get("value")
        if isinstance(value, bool):
            value = str(value).lower()
        return (str(claim["field_name"]), str(value).strip(), claim.get("currency"))

    def render(claim: dict[str, Any]) -> str:
        field = str(claim["field_name"])
        value = claim.get("value")
        if field == "manager_approval":
            value = "Yes" if value is True or str(value).casefold() in {"yes", "approved", "true"} else "No"
        currency = claim.get("currency")
        value_text = f"{currency} {value}" if currency and field in {"amount", "payment_amount"} else str(value)
        labels = {"amount": "Invoice amount", "payment_amount": "Payment amount",
                  "invoice_id": "Invoice ID", "vendor": "Vendor", "category": "Category",
                  "date": "Date", "manager_approval": "Manager approval", "payment_status": "Payment status"}
        return f"{labels[field]}: {value_text}"

    for case in gold_cases:
        is_document_fixture = "document_text" in case
        expected = [claim for claim in case.get("expected_claims" if is_document_fixture else "claims", [])
                    if claim.get("field_name") in supported]
        evidence_id = f"benchmark-{case['id']}"
        document_text = case["document_text"] if is_document_fixture else "\n".join(render(claim) for claim in expected)
        predicted = extract_text(document_text, evidence_id, f"{case['id']}.txt")
        gold_counts = Counter(fact_key(claim) for claim in expected)
        predicted_counts = Counter(fact_key(claim) for claim in predicted if claim.get("field_name") in supported)
        matched = sum(min(count, predicted_counts[key]) for key, count in gold_counts.items())
        tp = matched
        fp = sum(predicted_counts.values()) - matched
        fn = sum(gold_counts.values()) - matched
        true_positive += tp
        false_positive += fp
        false_negative += fn
        exact_cases += gold_counts == predicted_counts
        for field in supported:
            field_gold = Counter({key: count for key, count in gold_counts.items() if key[0] == field})
            field_predicted = Counter({key: count for key, count in predicted_counts.items() if key[0] == field})
            matched_field = sum(min(count, field_predicted[key]) for key, count in field_gold.items())
            counts = field_counts.setdefault(field, Counter())
            counts.update({"tp": matched_field,
                           "fp": sum(field_predicted.values()) - matched_field,
                           "fn": sum(field_gold.values()) - matched_field})

    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    per_field = {}
    for field, counts in sorted(field_counts.items()):
        p = counts["tp"] / (counts["tp"] + counts["fp"]) if counts["tp"] + counts["fp"] else 0.0
        r = counts["tp"] / (counts["tp"] + counts["fn"]) if counts["tp"] + counts["fn"] else 0.0
        per_field[field] = {"precision": round(p, 4), "recall": round(r, 4),
                            "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
                            "support": counts["tp"] + counts["fn"]}
    return {
        "scope": "labeled synthetic text; does not measure OCR, real business layouts, or scanned documents",
        "case_count": len(gold_cases), "fact_exact_match_accuracy": round(exact_cases / len(gold_cases), 4) if gold_cases else 0.0,
        "micro_precision": round(precision, 4), "micro_recall": round(recall, 4), "micro_f1": round(f1, 4),
        "true_positive": true_positive, "false_positive": false_positive, "false_negative": false_negative,
        "per_field": per_field,
    }


def grounding_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Score reviewer-annotated answer claims; never use an LLM to judge its own output."""
    total = cited = supported_cited = unsupported = 0
    for record in records:
        claims = record.get("claims")
        if not isinstance(claims, list):
            raise ValueError(f"{record.get('case_id', 'answer')}: claims must be a list")
        for claim in claims:
            if not isinstance(claim.get("supported"), bool):
                raise ValueError(f"{record.get('case_id', 'answer')}: every claim needs a reviewer boolean 'supported'")
            cited_ids = claim.get("evidence_ids", [])
            if not isinstance(cited_ids, list):
                raise ValueError(f"{record.get('case_id', 'answer')}: evidence_ids must be a list")
            total += 1
            has_citation = bool(cited_ids)
            cited += has_citation
            supported_cited += has_citation and claim["supported"]
            unsupported += not claim["supported"]
    return {
        "annotated_answer_count": len(records), "claim_count": total,
        "citation_coverage": round(cited / total, 4) if total else None,
        "citation_support_precision": round(supported_cited / cited, 4) if cited else None,
        "unsupported_claim_rate": round(unsupported / total, 4) if total else None,
        "annotation_source": "human reviewer labels",
    }


def provider_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize captured provider runs; costs and latency are caller supplied measurements."""
    if not records:
        return {"provider_call_count": 0, "fallback_count": 0, "fallback_rate": None,
                "success_rate": None, "latency_ms": None, "total_cost_usd": None, "total_tokens": None,
                "scope": "no provider-run records supplied; deterministic benchmark does not call an LLM"}
    records = [
        row["provider_run_measurement"]
        if isinstance(row.get("provider_run_measurement"), dict) else row
        for row in records
    ]
    fallbacks = sum(bool(row.get("fallback_reason")) or
                    row.get("provider_used") != row.get("provider_requested") for row in records)
    latencies = [float(row["latency_ms"]) for row in records if row.get("latency_ms") is not None]
    costs = [float(row["cost_usd"]) for row in records if row.get("cost_usd") is not None]
    def reported_tokens(row: dict[str, Any]) -> int | None:
        usage = row.get("token_usage") or row.get("provider_usage") or {}
        if not isinstance(usage, dict):
            return None
        count = usage.get("total_tokens") if isinstance(usage, dict) else None
        if count is None and isinstance(usage, dict):
            parts = [usage.get(key) for key in ("input_tokens", "output_tokens")]
            count = sum(value for value in parts if isinstance(value, (int, float))) if any(
                isinstance(value, (int, float)) for value in parts) else None
        return int(count) if isinstance(count, (int, float)) else None

    token_counts = [count for row in records if (count := reported_tokens(row)) is not None]
    statuses = [row["success"] for row in records if isinstance(row.get("success"), bool)]
    result = {
        "provider_call_count": len(records), "fallback_count": fallbacks,
        "fallback_rate": round(fallbacks / len(records), 4),
        "success_rate": round(sum(statuses) / len(statuses), 4) if statuses else None,
        "latency_ms": {"p50": round(percentile(latencies, .50), 2),
                       "p95": round(percentile(latencies, .95), 2)} if latencies else None,
        "total_cost_usd": round(sum(costs), 6) if costs else None,
        "total_tokens": sum(token_counts) if token_counts else None,
        "scope": "provider run records; latency, cost, and success are supplied by the collector",
    }
    by_provider: dict[str, list[dict[str, Any]]] = {}
    for row in records:
        by_provider.setdefault(str(row.get("provider_requested") or "unknown"), []).append(row)
    result["by_requested_provider"] = {
        provider: {
            "calls": len(rows),
            "success_rate": round(sum(row["success"] for row in rows if isinstance(row.get("success"), bool)) /
                                   sum(isinstance(row.get("success"), bool) for row in rows), 4)
                           if any(isinstance(row.get("success"), bool) for row in rows) else None,
            "fallback_rate": round(sum(bool(row.get("fallback_reason")) or
                                        row.get("provider_used") != row.get("provider_requested")
                                        for row in rows) / len(rows), 4),
            "latency_ms": {"p50": round(percentile([float(row["latency_ms"]) for row in rows
                                                     if row.get("latency_ms") is not None], .50), 2),
                           "p95": round(percentile([float(row["latency_ms"]) for row in rows
                                                     if row.get("latency_ms") is not None], .95), 2)}
                          if any(row.get("latency_ms") is not None for row in rows) else None,
            "total_cost_usd": round(sum(float(row["cost_usd"]) for row in rows
                                         if row.get("cost_usd") is not None), 6)
                               if any(row.get("cost_usd") is not None for row in rows) else None,
            "total_tokens": sum(count for row in rows if (count := reported_tokens(row)) is not None) or None,
        }
        for provider, rows in sorted(by_provider.items())
    }
    return result


def retrieval_metrics(records: list[dict[str, Any]], k: int = 5) -> dict[str, Any]:
    """Score reviewer-labeled retrieval results without judging relevance with a model."""
    if k < 1:
        raise ValueError("retrieval K must be at least 1")
    if not records:
        return {"query_count": 0, "k": k, "precision_at_k": None, "recall_at_k": None,
                "f1_at_k": None, "hit_rate": None, "mean_reciprocal_rank": None,
                "scope": "not measured; supply human-labeled retrieval annotations"}
    totals = {"precision": 0.0, "recall": 0.0, "f1": 0.0, "hit": 0.0, "rr": 0.0}
    for index, row in enumerate(records):
        expected = row.get("relevant_evidence_ids")
        retrieved = row.get("retrieved_evidence_ids")
        if not isinstance(expected, list) or not isinstance(retrieved, list):
            raise ValueError(f"retrieval annotation {index + 1}: expected and retrieved IDs must be lists")
        if not all(isinstance(value, str) and value for value in expected + retrieved):
            raise ValueError(f"retrieval annotation {index + 1}: evidence IDs must be non-empty strings")
        relevant = set(expected)
        ranked = list(dict.fromkeys(retrieved))[:k]
        hits = relevant.intersection(ranked)
        precision = len(hits) / k
        recall = len(hits) / len(relevant) if relevant else 1.0
        totals["precision"] += precision
        totals["recall"] += recall
        totals["f1"] += 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        totals["hit"] += bool(hits)
        totals["rr"] += 1 / (min(ranked.index(item) for item in hits) + 1) if hits else 0.0
    count = len(records)
    precision, recall = totals["precision"] / count, totals["recall"] / count
    return {"query_count": count, "k": k, "precision_at_k": round(precision, 4),
            "recall_at_k": round(recall, 4),
            "f1_at_k": round(totals["f1"] / count, 4),
            "hit_rate": round(totals["hit"] / count, 4),
            "mean_reciprocal_rank": round(totals["rr"] / count, 4),
            "scope": "human-labeled evidence IDs; K is the number of retrieved IDs supplied per query"}
