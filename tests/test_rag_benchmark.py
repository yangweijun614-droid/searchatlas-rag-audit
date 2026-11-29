import json
import unittest
from pathlib import Path

from searchatlas.rag_benchmark import run_benchmark

ROOT = Path(__file__).resolve().parents[1]


class RagBenchmarkTests(unittest.TestCase):
    def test_three_groups_and_known_labels(self):
        payload = json.loads((ROOT / "examples/chinese_rag_benchmark.json").read_text(encoding="utf-8"))
        report, graphs = run_benchmark(payload)
        self.assertEqual(report["dataset"]["cases"], 100)
        self.assertEqual(report["dataset"]["groups"], {"single": 60, "multi": 25, "unanswerable": 15})
        self.assertEqual(len(graphs["bm25"]), 100)
        self.assertEqual(len(graphs["bm25_expanded"]), 100)
        self.assertEqual(len(report["runs"]["bm25"]["cases"]), 100)

    def test_unanswerable_is_excluded_from_recall_and_missing_labels_are_rejected(self):
        source = {
            "passages": [{"id": "T1", "text": "飞机退票费须由部门负责人审批。"}],
            "cases": [
                {"case_id": "a", "question": "退票费由谁审批？", "expected_ids": ["T1"]},
                {"case_id": "b", "question": "家用电费怎么补贴？", "expected_ids": []},
            ],
        }
        report, _ = run_benchmark(source)
        baseline = report["runs"]["bm25"]
        self.assertEqual(baseline["metrics"]["recall_at_5"], 1.0)
        self.assertEqual(baseline["metrics"]["no_answer_abstention_rate"], 1.0)
        self.assertEqual(baseline["cases"][0]["top_5"], ["T1"])
        self.assertIsNone(baseline["cases"][1]["recall_at_5"])
        source["cases"][0]["expected_ids"] = ["unknown"]
        with self.assertRaisesRegex(ValueError, "unknown expected passage"):
            run_benchmark(source)


if __name__ == "__main__":
    unittest.main()
