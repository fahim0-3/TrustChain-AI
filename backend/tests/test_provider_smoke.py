import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from evaluations import provider_smoke


class ProviderSmokeTests(unittest.TestCase):
    def run_check(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = provider_smoke.main()
        return code, json.loads(output.getvalue())

    def test_unconfigured_run_checks_fixture_without_network(self):
        with patch.dict("os.environ", {}, clear=True), \
             patch("app.proposal_provider.urlopen") as network:
            code, result = self.run_check()
        network.assert_not_called()
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "configuration_required")
        self.assertEqual(result["deterministic_preflight"]["decision"], "APPROVE")

    def test_auto_groq_with_default_model_passes_actual_auditor_and_gate(self):
        response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "decision": "APPROVE", "rationale": "Synthetic evidence supports approval.",
            "evidence_ids": ["synthetic-invoice"]})}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}}
        with patch.dict("os.environ", {"GROQ_API_KEY": "test-key"}, clear=True), \
             patch("app.proposal_provider.urlopen", return_value=io.BytesIO(json.dumps(response).encode())):
            code, result = self.run_check()
        self.assertEqual(code, 0)
        self.assertEqual(result["audit_verdict"], "AGREE")
        self.assertEqual(result["final_decision"], "APPROVE")
        self.assertEqual(result["model"], "openai/gpt-oss-20b")
        self.assertEqual(result["provider_run_measurement"]["token_usage"]["total_tokens"], 30)

    def test_provider_timeout_is_reported_as_failure_with_safe_fallback(self):
        with patch.dict("os.environ", {"GROQ_API_KEY": "test-key"}, clear=True), \
             patch("app.proposal_provider.urlopen", side_effect=TimeoutError):
            code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(result["provider"], "deterministic")
        self.assertEqual(result["final_decision"], "APPROVE")
        self.assertFalse(result["provider_run_measurement"]["success"])
        self.assertEqual(result["fallback_reason"], "provider_unavailable_or_invalid_response")

    def test_fixture_failure_prevents_provider_call(self):
        with patch("evaluations.provider_smoke.decision_gate", return_value=("MANUAL_REVIEW", [])), \
             patch("evaluations.provider_smoke.propose_with_provider") as provider:
            code, result = self.run_check()
        provider.assert_not_called()
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "fixture_failed")
