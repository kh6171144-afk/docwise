"""Run with python -m unittest test_adaptive_retrieval from backend."""
import unittest

from app.answers import verified_excerpt
from app.retrieval import select_passages


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(section_id=i, passage_index=1, text=f"Sample {i}", cosine=0.51)
            for i in range(25)
        ]

    def test_caps_and_semantic_only(self):
        for question, cap in [("When?", 5), ("Explain this", 10), ("Compare methods", 20)]:
            result = select_passages(question, self.rows, self.rows)
            self.assertEqual(len(result), cap)
            self.assertNotIn("cosine", result[0])
        self.assertEqual(select_passages("When?", [], []), [])

    def test_cutoff_and_keyword_fallback(self):
        self.rows[3]["cosine"] = 0.31
        self.rows[4]["cosine"] = 0.46
        hits = select_passages("When?", self.rows[:5], self.rows[:5])
        self.assertEqual([p["section_id"] for p in hits], [0, 1, 2, 4])
        self.assertEqual(len(select_passages("When?", self.rows, [])), 3)

    def test_budget_and_duplicates(self):
        rows = [self.rows[0], *self.rows]
        hits = select_passages("List methods", rows, rows, byte_budget=16)
        self.assertEqual([p["section_id"] for p in hits], [0, 1])

    def test_raw_quote_and_ambiguous_reference(self):
        raw = "The dis-\ntance between two points can be measured directly."
        quote = raw.replace("-\n", "")
        self.assertEqual(verified_excerpt(quote, 1, {1: "noise", 2: raw}), (2, raw))
        self.assertIsNone(verified_excerpt(quote, 1, {1: "noise", 2: raw, 3: raw}))
        self.assertIsNone(verified_excerpt("points", 1, {1: "noise", 2: raw}))
        self.assertIsNone(verified_excerpt("invented", 1, {1: raw}))
