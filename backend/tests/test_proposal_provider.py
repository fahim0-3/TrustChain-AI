import io
import json
import unittest
from unittest.mock import patch

from app.proposal_provider import propose_with_provider


CASE = {
    "claims": [{"field_name": "amount", "value": "125.50", "currency": "INR", "evidence_id": "source-1"}],
    "documents": [{"id": "document-1", "extraction_status": "complete"}],
}
FALLBACK = {"decision": "APPROVE", "rationale": "Deterministic checks passed.",
            "evidence_ids": ["source-1"], "proposal_source": "deterministic-fallback-v1"}
CONFIG = {"LLM_PRIMARY_PROVIDER": "openai", "OPENAI_API_KEY": "test-key",
          "LLM_MODEL": "test-model", "LLM_API_BASE_URL": "https://example.invalid/v1"}
GROQ_CONFIG = {"LLM_PRIMARY_PROVIDER": "groq", "GROQ_API_KEY": "test-groq-key",
               "LLM_MODEL": "openai/gpt-oss-20b", "LLM_API_BASE_URL": "https://api.openai.com/v1"}


def provider_response(proposal, usage=None):
    payload = {"status": "completed", "usage": usage or {}, "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps(proposal)}]}]}
    return io.BytesIO(json.dumps(payload).encode())


def groq_response(proposal, finish_reason="stop"):
    payload = {"choices": [{"finish_reason": finish_reason,
                            "message": {"content": json.dumps(proposal)}}]}
    return io.BytesIO(json.dumps(payload).encode())


class ProposalProviderTests(unittest.TestCase):
    def test_unconfigured_provider_uses_deterministic_fallback(self):
        with patch.dict("os.environ", {"LLM_PRIMARY_PROVIDER": "none"}, clear=False):
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["decision"], "APPROVE")
        self.assertEqual(proposal["provider_id"], "deterministic")
        self.assertEqual(proposal["provider_fallback_reason"], "provider_not_configured")

    def test_auto_provider_selects_configured_groq_and_default_model(self):
        output = {"decision": "APPROVE", "rationale": "Evidence supports the proposal.",
                  "evidence_ids": ["source-1"]}
        with patch.dict("os.environ", {"LLM_PRIMARY_PROVIDER": "auto",
                                        "GROQ_API_KEY": "test-groq-key", "LLM_MODEL": ""}, clear=True), \
             patch("app.proposal_provider._call_groq", return_value=(output, {})) as call:
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["provider_id"], "groq")
        self.assertEqual(proposal["model_id"], "openai/gpt-oss-20b")
        self.assertIsNone(proposal["provider_fallback_reason"])
        self.assertEqual(call.call_args.args[0], "openai/gpt-oss-20b")

    def test_auto_provider_without_credentials_keeps_safe_deterministic_path(self):
        with patch.dict("os.environ", {"LLM_PRIMARY_PROVIDER": "auto"}, clear=True):
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["provider_id"], "deterministic")
        self.assertEqual(proposal["provider_fallback_reason"], "provider_not_configured")

    def test_openai_structured_proposal_is_accepted_with_case_citations(self):
        output = {"decision": "APPROVE", "rationale": "Evidence supports the proposal.",
                  "evidence_ids": ["source-1"]}
        with patch.dict("os.environ", CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen", return_value=provider_response(output)) as request:
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["proposal_source"], "openai-responses")
        self.assertEqual(proposal["provider_id"], "openai")
        self.assertEqual(proposal["model_id"], "test-model")
        self.assertIsNone(proposal["provider_fallback_reason"])
        self.assertIn("/responses", request.call_args.args[0].full_url)

    def test_openai_usage_is_recorded_only_when_provider_returns_it(self):
        output = {"decision": "APPROVE", "rationale": "Evidence supports the proposal.",
                  "evidence_ids": ["source-1"]}
        response = provider_response(output, {"input_tokens": 123, "output_tokens": 27, "total_tokens": 150})
        with patch.dict("os.environ", CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen", return_value=response):
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["provider_usage"],
                         {"input_tokens": 123, "output_tokens": 27, "total_tokens": 150})

    def test_invalid_or_out_of_case_citation_falls_back(self):
        output = {"decision": "APPROVE", "rationale": "Unsupported.",
                  "evidence_ids": ["invented-source"]}
        with patch.dict("os.environ", CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen", return_value=provider_response(output)):
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["decision"], FALLBACK["decision"])
        self.assertEqual(proposal["provider_fallback_reason"], "provider_unavailable_or_invalid_response")

    def test_groq_structured_proposal_uses_free_provider_endpoint(self):
        output = {"decision": "APPROVE", "rationale": "Evidence supports the proposal.",
                  "evidence_ids": ["source-1"]}
        with patch.dict("os.environ", GROQ_CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen", return_value=groq_response(output)) as request:
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["proposal_source"], "groq-chat-completions")
        self.assertEqual(proposal["provider_id"], "groq")
        self.assertEqual(proposal["model_id"], "openai/gpt-oss-20b")
        self.assertIsNone(proposal["provider_fallback_reason"])
        sent = request.call_args.args[0]
        self.assertEqual(sent.full_url, "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(sent.get_header("Authorization"), "Bearer test-groq-key")
        self.assertEqual(sent.get_header("User-agent"), "TrustChainAI/1.0")
        body = json.loads(sent.data)
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertEqual(body["messages"][1]["role"], "user")

    def test_groq_incomplete_output_falls_back(self):
        output = {"decision": "APPROVE", "rationale": "Partial.", "evidence_ids": ["source-1"]}
        with patch.dict("os.environ", GROQ_CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen", return_value=groq_response(output, "length")):
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["provider_id"], "deterministic")
        self.assertEqual(proposal["provider_fallback_reason"], "provider_unavailable_or_invalid_response")

    def test_routing_skips_provider_for_fixed_or_unresolved_cases(self):
        cases = [
            (CASE, [{"action": "REJECT"}], [], [], {**FALLBACK, "decision": "REJECT"},
             "routed_confirmed_reject"),
            (CASE, [], [], ["vendor"], {**FALLBACK, "decision": "MANUAL_REVIEW"},
             "routed_manual_review"),
            (CASE, [], [{"severity": "high"}], [], {**FALLBACK, "decision": "MANUAL_REVIEW"},
             "routed_manual_review"),
            ({**CASE, "documents": [{"id": "document-1", "extraction_status": "pending"}]},
             [], [], [], {**FALLBACK, "decision": "MANUAL_REVIEW"}, "routed_incomplete_extraction"),
            ({"claims": [], "documents": []}, [], [], [], FALLBACK, "routed_no_claims"),
        ]
        with patch.dict("os.environ", GROQ_CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen") as request:
            for case, checks, contradictions, missing, fallback, reason in cases:
                with self.subTest(reason=reason):
                    proposal = propose_with_provider(case, checks, contradictions, missing, fallback)
                    self.assertEqual(proposal["provider_id"], "deterministic")
                    self.assertEqual(proposal["provider_fallback_reason"], reason)
                    self.assertEqual(proposal["decision"], fallback["decision"])
            request.assert_not_called()

    def test_provider_timeout_falls_back_without_leaking_error_details(self):
        with patch.dict("os.environ", CONFIG, clear=False), \
             patch("app.proposal_provider.urlopen", side_effect=TimeoutError("sensitive detail")):
            proposal = propose_with_provider(CASE, [], [], [], FALLBACK)
        self.assertEqual(proposal["decision"], FALLBACK["decision"])
        self.assertNotIn("sensitive detail", str(proposal))


if __name__ == "__main__":
    unittest.main()
