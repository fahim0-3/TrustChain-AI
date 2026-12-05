import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluations.run import main
from evaluations.metrics import provider_metrics, retrieval_metrics


class EvaluationGateTests(unittest.TestCase):
    def test_provider_metrics_accept_smoke_output_and_flat_records(self):
        records = [
            {"status": "passed", "provider_run_measurement": {
                "provider_requested": "groq", "provider_used": "groq",
                "fallback_reason": None, "latency_ms": 800, "success": True,
                "token_usage": {"input_tokens": 30, "output_tokens": 10, "total_tokens": 40},
            }},
            {"provider_requested": "openai", "provider_used": "deterministic",
             "fallback_reason": "timeout", "latency_ms": 1200, "success": False,
             "provider_usage": {"input_tokens": 8, "output_tokens": 2}},
        ]

        metrics = provider_metrics(records)

        self.assertEqual(metrics["provider_call_count"], 2)
        self.assertEqual(metrics["fallback_count"], 1)
        self.assertEqual(metrics["fallback_rate"], 0.5)
        self.assertEqual(metrics["success_rate"], 0.5)
        self.assertEqual(metrics["latency_ms"], {"p50": 800, "p95": 1200})
        self.assertEqual(metrics["total_tokens"], 50)
        self.assertEqual(metrics["by_requested_provider"]["groq"]["total_tokens"], 40)
        self.assertEqual(metrics["by_requested_provider"]["openai"]["total_tokens"], 10)

    def test_retrieval_metrics_score_human_labeled_ranked_evidence(self):
        metrics = retrieval_metrics([
            {"case_id": "one", "relevant_evidence_ids": ["a", "b"],
             "retrieved_evidence_ids": ["b", "x"]},
            {"case_id": "two", "relevant_evidence_ids": ["c"],
             "retrieved_evidence_ids": ["x", "c"]},
        ], k=2)

        self.assertEqual(metrics["query_count"], 2)
        self.assertEqual(metrics["precision_at_k"], 0.5)
        self.assertEqual(metrics["recall_at_k"], 0.75)
        self.assertEqual(metrics["f1_at_k"], 0.5833)
        self.assertEqual(metrics["hit_rate"], 1.0)
        self.assertEqual(metrics["mean_reciprocal_rank"], 0.75)

    def test_retrieval_metrics_reject_malformed_evidence_ids(self):
        with self.assertRaisesRegex(ValueError, "non-empty strings"):
            retrieval_metrics([{"relevant_evidence_ids": ["a"], "retrieved_evidence_ids": [""]}])

    def test_retrieval_metrics_reject_nonpositive_cutoff(self):
        with self.assertRaisesRegex(ValueError, "at least 1"):
            retrieval_metrics([], k=0)

    def test_incorrect_prediction_causes_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = Path(directory) / "wrong-label.jsonl"
            dataset.write_text(json.dumps({"id": "bad-label", "expected": "APPROVE", "claims": []}) + "\n")
            with patch("sys.argv", ["evaluate", str(dataset), "--min-contradiction-recall", "0"]), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as error:
                    main()
            self.assertEqual(error.exception.code, 1)
            self.assertFalse(json.loads(output.getvalue())["passed"])
