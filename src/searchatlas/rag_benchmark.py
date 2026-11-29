"""Run a reproducible, offline Chinese RAG retrieval benchmark."""

import argparse
from collections import Counter
import json
from math import log1p
from pathlib import Path
import re
from statistics import mean

from searchatlas.rag_audit import audit_traces


TOP_K = 5
MIN_CITATION_SCORE = 2.5
MAX_CITATIONS = 2
EXPANSIONS = {
    "魔都": "上海", "旅费": "差旅报销", "外派": "出差",
    "住酒店": "住宿费", "网约车": "打车", "路线单": "行程明细",
    "文具": "办公用品", "建档": "入库", "合作商": "供应商",
    "到账": "打款", "离岗": "离职", "工牌": "公司证件",
    "漏刷": "漏打卡 补卡", "补录": "补卡", "带薪休假": "年假",
    "远程接入": "VPN", "公司内网": "VPN", "主板": "硬件",
    "线上": "生产系统", "撤回计划": "回滚方案", "一星期": "7个自然日",
    "不明来信": "钓鱼邮件", "客户名单": "客户数据",
    "不见了": "遗失", "访问记录": "访问日志", "留存": "保留",
}


def _terms(text):
    words = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text.casefold())
    for word in words:
        if word.isascii() or len(word) == 1:
            yield word
        else:
            yield from (word[index:index + 2] for index in range(len(word) - 1))


class BM25:
    def __init__(self, passages):
        self.passages = passages
        self.counts = [Counter(_terms(passage["text"])) for passage in passages]
        lengths = [counts.total() for counts in self.counts]
        average = mean(lengths) or 1
        self.norms = [1.2 * (0.25 + 0.75 * length / average) for length in lengths]
        frequencies = Counter(term for counts in self.counts for term in counts)
        self.weights = {
            term: log1p((len(passages) - count + 0.5) / (count + 0.5))
            for term, count in frequencies.items()
        }

    def search(self, query):
        terms = sorted(set(_terms(query)) & self.weights.keys())
        scores = []
        for passage, counts, norm in zip(self.passages, self.counts, self.norms):
            score = sum(
                self.weights[term] * (2.2 * counts[term]) / (counts[term] + norm)
                for term in terms if counts[term]
            )
            if score > 0:
                scores.append((score, passage))
        return sorted(scores, key=lambda result: (-result[0], result[1]["id"]))[:TOP_K]


def _validated_dataset(payload):
    if not isinstance(payload, dict):
        raise ValueError("benchmark dataset must be an object")
    passages, cases = payload.get("passages"), payload.get("cases")
    ids = set()
    for name, rows, key, field in (
        ("passages", passages, "id", "text"), ("cases", cases, "case_id", "question"),
    ):
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{name} must be a nonempty array")
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or any(
                not isinstance(row.get(item), str) or not row[item].strip()
                for item in (key, field)
            ):
                raise ValueError(f"each {name} record requires {key} and {field}")
            if row[key] in seen:
                raise ValueError(f"duplicate {key}: {row[key]}")
            seen.add(row[key])
            if name == "cases":
                references = row.get("expected_ids")
                if not isinstance(references, list) or any(not isinstance(ref, str) for ref in references):
                    raise ValueError(f"{row[key]} expected_ids must be an array of strings")
                if set(references) - ids:
                    raise ValueError(f"{row[key]} has unknown expected passage")
                if len(references) != len(set(references)):
                    raise ValueError(f"{row[key]} repeats an expected passage")
        if name == "passages":
            ids = seen
    return passages, cases


def _group(expected):
    if not expected:
        return "unanswerable"
    return "single" if len(expected) == 1 else "multi"


def _expand(question):
    terms = [word for alias, word in EXPANSIONS.items() if alias in question]
    return " ".join([question, *terms])


def _average(values):
    return mean(values) if values else None


def _metrics(rows):
    answerable = [row for row in rows if row["group"] != "unanswerable"]
    unanswerable = [row for row in rows if row["group"] == "unanswerable"]
    return {
        "cases": len(rows),
        "recall_at_5": _average([row["recall_at_5"] for row in answerable]),
        "all_evidence_at_5": _average([row["recall_at_5"] == 1 for row in answerable]),
        "citation_recall": _average([row["citation_recall"] for row in answerable]),
        "no_answer_abstention_rate": _average([row["abstained"] for row in unanswerable]),
        "answerable_abstention_rate": _average([row["abstained"] for row in answerable]),
    }


def run_benchmark(payload):
    """Run both strategies with the same corpus, labels and citation policy."""
    passages, cases = _validated_dataset(payload)
    ranker = BM25(passages)
    groups = Counter(_group(case["expected_ids"]) for case in cases)
    runs = {}
    graphs = {}
    for name, rewrite in (("bm25", None), ("bm25_expanded", _expand)):
        traces = []
        rows = []
        for case in cases:
            question = case["question"]
            query = rewrite(question) if rewrite else question
            retrieved = ranker.search(query)
            candidates = [passage for _, passage in retrieved]
            selected = [
                passage for score, passage in retrieved if score >= MIN_CITATION_SCORE
            ][:MAX_CITATIONS]
            citations = [{"id": passage["id"], "quote": passage["text"]} for passage in selected]
            traces.append({
                **case, "queries": [{"id": "retrieval", "query": query, "hits": candidates}],
                "answer": "\n".join(passage["text"] for passage in selected) or "没有足够的检索证据。",
                "citations": citations, "abstained": not bool(citations),
            })
            rows.append({
                "case_id": case["case_id"], "group": _group(case["expected_ids"]),
                "top_5": [passage["id"] for passage in candidates],
                "rank_scores": [round(score, 6) for score, _ in retrieved],
                "abstained": not bool(citations),
            })
        audit, graphs[name] = audit_traces(traces)
        for row, item in zip(rows, audit["cases"]):
            expected = set(item["expected_ids"])
            covered = expected.intersection(item["verified_citation_ids"])
            row["recall_at_5"] = item["trace_recall"]
            row["citation_recall"] = len(covered) / len(expected) if expected else None
            row["audit"] = item
        runs[name] = {
            "metrics": _metrics(rows),
            "by_group": {group: _metrics([row for row in rows if row["group"] == group])
                         for group in sorted(groups)},
            "cases": rows,
        }
    return {
        "dataset": {"passages": len(passages), "cases": len(cases), "groups": dict(groups)},
        "protocol": {"top_k": TOP_K, "max_citations": MAX_CITATIONS, "min_citation_score": MIN_CITATION_SCORE},
        "runs": runs,
    }, graphs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="benchmark JSON corpus and questions")
    parser.add_argument("--output", type=Path, required=True, help="directory for the report and graphs")
    args = parser.parse_args()
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report, graphs = run_benchmark(payload)
        args.output.mkdir(parents=True, exist_ok=True)
        results = {"report.json": report, **{f"{name}_graphs.json": records for name, records in graphs.items()}}
        for name, value in results.items():
            (args.output / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Evaluated {report['dataset']['cases']} cases across {len(graphs)} strategies.")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"rag_benchmark: {exc}\n")


if __name__ == "__main__":
    main()
