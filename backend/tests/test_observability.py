import json
import logging
import unittest

from app.observability import JsonLogFormatter, correlation_id_var


class ObservabilityTests(unittest.TestCase):
    def test_json_log_contains_request_correlation_and_safe_fields(self):
        token = correlation_id_var.set("request-123")
        try:
            record = logging.LogRecord("trustchain", logging.INFO, "", 0,
                                       "http.request.completed", (), None)
            record.event_fields = {"status_code": 200, "duration_ms": 12.5}
            formatted = json.loads(JsonLogFormatter().format(record))
        finally:
            correlation_id_var.reset(token)

        self.assertEqual(formatted["correlation_id"], "request-123")
        self.assertEqual(formatted["event"], "http.request.completed")
        self.assertEqual(formatted["status_code"], 200)
        self.assertEqual(formatted["duration_ms"], 12.5)
        self.assertNotIn("password", formatted)
        self.assertNotIn("document_text", formatted)


if __name__ == "__main__":
    unittest.main()
