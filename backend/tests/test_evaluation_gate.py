import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluations.run import main


class EvaluationGateTests(unittest.TestCase):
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
