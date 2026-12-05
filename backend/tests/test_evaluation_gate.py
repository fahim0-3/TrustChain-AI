import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluations.run import main
from evaluations.metrics import provider_metrics


class EvaluationGateTests(unittest.TestCase):
    def test_provider_metrics_accept_smoke_output_and_flat_records(self):
        records = [
            {"status": "passed", "provider_run_measurement": {
                "provider_requested": "groq", "provider_used": "groq",
                "fallback_reason": None, "latency_ms": 800, "success": True,
            }},
            {"provider_requested": "openai", "provider_used": "deterministic",
             "fallback_reason": "timeout", "latency_ms": 1200, "success": False},
        ]

        metrics = provider_metrics(records)

        self.assertEqual(metrics["provider_call_count"], 2)
        self.assertEqual(metrics["fallback_count"], 1)
        self.assertEqual(metrics["fallback_rate"], 0.5)
        self.assertEqual(metrics["success_rate"], 0.5)
        self.assertEqual(metrics["latency_ms"], {"p50": 800, "p95": 1200})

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
