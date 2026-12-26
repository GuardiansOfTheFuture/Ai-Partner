import unittest
import json
from pathlib import Path
from eval.compare import compare

from backend.services.retrieval import Passage, rerank, pack, terms


class RetrievalTests(unittest.TestCase):
    def test_chinese_and_technical_terms(self):
        self.assertEqual(terms("Redis 缓存穿透"), ["redis", "缓存", "存穿", "穿透"])

    def test_stable_fallback_and_duplicate_collapse(self):
        a = Passage("a", "hello world")
        b = Passage("b", "Paper")
        self.assertEqual(rerank("other", [a, Passage("x", "hello  world"), b]), [a, b])
        self.assertEqual(rerank("", [a, b], 0), [])
        self.assertEqual(rerank("any", [Passage("", " ")]), [])

    def test_text_match_and_budget(self):
        rows = [Passage("指南", "网络设置"), Passage("文档#3", "如何清理 Redis 缓存")]
        self.assertEqual(rerank("Redis", rows, 1), [rows[1]])
        self.assertIn("[文档#3]", pack(rerank("Redis", rows)))
        self.assertEqual(pack(rows, 3), "")
        for size in range(50):
            self.assertLessEqual(len(pack(rows, size)), size)

    def test_budget_includes_headers_and_separators(self):
        rows = [Passage("a\nb", "a" * 1000)] * 4
        context = pack(rows)
        self.assertTrue(context.startswith("[a_b]"))
        self.assertEqual(len(context), 2400)

    def test_replay_reports_regressions_and_misses(self):
        cases = json.loads((Path(__file__).resolve().parents[1] / "eval/retrieval_cases.json")
                           .read_text(encoding="utf8"))
        result = compare(cases)
        self.assertEqual(result["n"], 12)
        self.assertEqual(result["regressions_1based"], [5, 11])
        self.assertAlmostEqual(result["input"]["hit@1"], 4 / 12)
        self.assertAlmostEqual(result["reranked"]["hit@1"], 9 / 12)
