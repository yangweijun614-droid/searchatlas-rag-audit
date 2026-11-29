"""Exercise the Chinese RAG audit from trace ingestion to graph diagnostics."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from searchatlas.rag_audit import audit_traces


def sample():
    return {
        "case_id": "policy-1",
        "question": "北京住宿和退票分别怎么报销？",
        "queries": [
            {"id": "search-policy", "query": "北京 差旅 报销", "hits": [
                {"id": "stay", "text": "北京住宿每天最高报销600元。"},
            ]},
            {"id": "search-ticket", "query": "退票 审批", "depends_on": ["search-policy"], "hits": [
                {"id": "ticket", "text": "退票费须经部门负责人审批。"},
                {"id": "materials", "text": "须提交电子行程单。"},
            ]},
        ],
        "answer": "退票费须经财务批准。须提交电子行程单。",
        "citations": [
            {"id": "ticket", "quote": "退票费须经财务批准。"},
            {"id": "materials", "quote": "须提交电子行程单。"},
            {"id": "other", "quote": "另有规定。"},
        ],
        "expected_ids": ["stay", "ticket", "tax"],
        "abstained": False,
    }


class RagAuditTests(unittest.TestCase):
    def test_diagnoses_failure_stages_and_excludes_invalid_support(self):
        report, graphs = audit_traces([sample()])
        item = report["cases"][0]
        self.assertEqual(item["missed_expected_ids"], ["tax"])
        self.assertEqual(item["retrieved_but_not_cited_ids"], ["stay"])
        self.assertEqual(item["quote_mismatch_ids"], ["ticket"])
        self.assertEqual(item["citation_not_retrieved_ids"], ["other"])
        self.assertEqual(item["verified_citation_ids"], ["materials"])
        self.assertEqual(item["verified_outside_expected_ids"], ["materials"])
        edges = {(edge["source"], edge["target"]) for edge in graphs[0]["graph"]["edges"]}
        self.assertIn(("q1", "q2"), edges)
        self.assertIn(("q2", "Answer"), edges)
        self.assertNotIn(("q1", "Answer"), edges)

    def test_abstention_empty_gold_has_undefined_recall(self):
        case = {
            "case_id": "no-answer", "question": "海外住宿能报吗？", "queries": [],
            "answer": "缺少制度依据。", "citations": [], "expected_ids": [], "abstained": True,
        }
        report, _ = audit_traces([case])
        self.assertIsNone(report["summary"]["macro_trace_recall"])
        self.assertEqual(report["summary"]["correct_abstentions"], 1)
        self.assertFalse(report["cases"][0]["unexpected_abstention"])

    def test_rejects_forward_dependency_and_duplicate_case(self):
        case = sample()
        case["queries"][0]["depends_on"] = ["search-ticket"]
        with self.assertRaisesRegex(ValueError, "earlier query"):
            audit_traces([case])
        with self.assertRaisesRegex(ValueError, "duplicate case_id"):
            audit_traces([sample(), sample()])

    def test_explicit_citation_source_must_contain_the_quote(self):
        case = sample()
        case["citations"] = [{"id": "stay", "quote": "最高报销600元", "query_id": "search-ticket"}]
        report, _ = audit_traces([case])
        self.assertEqual(report["cases"][0]["citation_not_retrieved_ids"], ["stay"])
        self.assertEqual(report["cases"][0]["verified_citation_ids"], [])

    def test_cli_exports_graphs_consumable_by_upstream_evaluator(self):
        # The parent fixture uses a unique directory on sandboxed Windows hosts.
        import os
        from uuid import uuid4

        base = Path(os.environ.get("SEARCHATLAS_TEST_TMP", tempfile.gettempdir()))
        paths = [base / f"searchatlas-audit-{uuid4().hex}.{ext}" for ext in ("json", "out")]
        trace_path, output = paths
        self.addCleanup(trace_path.unlink, missing_ok=True)
        self.addCleanup(output.rmdir)
        for name in ("report.json", "graphs.json", "metrics.json"):
            self.addCleanup((output / name).unlink, missing_ok=True)
        output.mkdir()
        trace_path.write_text(json.dumps(sample(), ensure_ascii=False), encoding="utf-8")
        run = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "searchatlas.rag_audit",
             "--input", str(trace_path), "--output", str(output)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        metrics_path = output / "metrics.json"
        run = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "searchatlas.evaluation", "diagnostics",
             "--input", str(output / "graphs.json"), "--output", str(metrics_path)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        self.assertEqual(metrics["cases"][0]["case_id"], "policy-1")


if __name__ == "__main__":
    unittest.main()
