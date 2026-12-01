import unittest

from app.repositories import new_source_failures


class LearningReliabilityTests(unittest.TestCase):
    def test_duplicate_sources_are_penalized_once_per_request(self):
        self.assertEqual(
            new_source_failures(["source-a", "source-a", "source-b"], set()),
            ["source-a", "source-b"],
        )

    def test_a_source_attributed_before_is_not_penalized_again(self):
        self.assertEqual(
            new_source_failures(["source-a", "source-b", "source-b"], {"source-a"}),
            ["source-b"],
        )

    def test_fully_repeated_source_set_has_no_new_updates(self):
        self.assertEqual(
            new_source_failures(["source-a", "source-a"], {"source-a"}),
            [],
        )


if __name__ == "__main__":
    unittest.main()
