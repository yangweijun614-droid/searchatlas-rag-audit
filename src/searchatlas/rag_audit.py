"""Audit recorded knowledge-base retrievals and verify their citations offline."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean

from searchatlas.evaluation.graphs import validate_graph


def _object(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def _items(value, name):
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value.strip()


def _ids(value, name):
    return {_text(item, name) for item in _items(value, name)}


def _edge(source, target, kind="evidence_derived", **fields):
    return {"source": source, "target": target, "edge_kind": kind, **fields}


def _audit_case(case, case_id):
    question = _text(case.get("question"), "question")
    answer = _text(case.get("answer"), "answer")
    expected = _ids(case.get("expected_ids"), "expected_ids")
    abstained = case.get("abstained")
    if not isinstance(abstained, bool):
        raise ValueError("abstained must be a boolean")

    nodes = [{"id": "Q0", "text": question}]
    edges = []
    query_nodes = {}
    retrieved = defaultdict(dict)

    for turn, raw_query in enumerate(_items(case.get("queries"), "queries"), start=1):
        query = _object(raw_query, "query")
        query_id = _text(query.get("id"), "query.id")
        if query_id in query_nodes:
            raise ValueError(f"duplicate query id: {query_id}")
        parents = _ids(query.get("depends_on", []), "query.depends_on")
        if parents - query_nodes.keys():
            raise ValueError(f"query {query_id} dependencies must refer to an earlier query")

        node_id = f"q{turn}"
        hit_ids = []
        for raw_hit in _items(query.get("hits"), "query.hits"):
            hit = _object(raw_hit, "hit")
            hit_id = _text(hit.get("id"), "hit.id")
            if query_id in retrieved[hit_id]:
                raise ValueError(f"duplicate hit {hit_id} in query {query_id}")
            retrieved[hit_id][query_id] = _text(hit.get("text"), "hit.text")
            hit_ids.append(hit_id)

        query_nodes[query_id] = node_id
        nodes.append({
            "id": node_id, "type": "Query", "text": _text(query.get("query"), "query.query"),
            "query_id": query_id, "turn": turn, "retrieved_ids": hit_ids,
        })
        if parents:
            edges.extend(_edge(query_nodes[parent], node_id) for parent in sorted(parents))
        else:
            edges.append(_edge("Q0", node_id, "constraint_use"))

    cited = set()
    missing_source = set()
    quote_mismatch = set()
    evidence_by_query = defaultdict(set)
    verified = set()
    verified_count = 0
    citations = _items(case.get("citations"), "citations")
    for raw_citation in citations:
        citation = _object(raw_citation, "citation")
        cited_id = _text(citation.get("id"), "citation.id")
        quote = _text(citation.get("quote"), "citation.quote")
        cited.add(cited_id)
        sources = retrieved.get(cited_id, {})
        if "query_id" in citation:
            source_id = _text(citation["query_id"], "citation.query_id")
            if source_id not in query_nodes:
                raise ValueError(f"unknown citation query_id: {source_id}")
            sources = {source_id: sources[source_id]} if source_id in sources else {}
        if not sources:
            missing_source.add(cited_id)
            continue
        matches = [source_id for source_id, passage in sources.items() if quote in passage]
        if not matches:
            quote_mismatch.add(cited_id)
            continue
        verified.add(cited_id)
        verified_count += 1
        for source_id in matches:
            evidence_by_query[source_id].add(cited_id)

    nodes.append({"id": "Answer", "text": answer, "abstained": abstained})
    for query_id in query_nodes:
        if query_id in evidence_by_query:
            edges.append(_edge(query_nodes[query_id], "Answer",
                               passage_ids=sorted(evidence_by_query[query_id])))
    graph = {"case_id": case_id, "graph": {"nodes": nodes, "edges": edges}}
    validate_graph(graph)

    found = expected & retrieved.keys()
    result = {
        "case_id": case_id,
        "expected_ids": sorted(expected),
        "retrieved_ids": sorted(retrieved),
        "verified_citation_ids": sorted(verified),
        "missed_expected_ids": sorted(expected - found),
        "retrieved_but_not_cited_ids": sorted(found - cited),
        "quote_mismatch_ids": sorted(quote_mismatch),
        "citation_not_retrieved_ids": sorted(missing_source),
        "verified_outside_expected_ids": sorted(verified - expected),
        "trace_recall": len(found) / len(expected) if expected else None,
        "citations_checked": len(citations),
        "citations_verified": verified_count,
        "correct_abstention": not expected and abstained and not citations,
        "unexpected_abstention": bool(expected) and abstained,
        "answered_without_expected_evidence": not abstained and not (verified & expected),
    }
    return result, graph


def audit_traces(traces):
    """Return a diagnosis report and upstream-compatible graph records."""
    records = _items(traces, "traces")
    if not records:
        raise ValueError("traces must contain at least one case")
    cases = []
    graphs = []
    seen = set()
    for raw_case in records:
        case = _object(raw_case, "case")
        case_id = _text(case.get("case_id"), "case_id")
        if case_id in seen:
            raise ValueError(f"duplicate case_id: {case_id}")
        seen.add(case_id)
        try:
            result, graph = _audit_case(case, case_id)
        except ValueError as exc:
            raise ValueError(f"{case_id}: {exc}") from exc
        cases.append(result)
        graphs.append(graph)

    recalls = [case["trace_recall"] for case in cases if case["trace_recall"] is not None]
    checked = sum(case["citations_checked"] for case in cases)
    verified = sum(case["citations_verified"] for case in cases)
    summary = {
        "cases": len(cases),
        "cases_with_expected_evidence": len(recalls),
        "macro_trace_recall": mean(recalls) if recalls else None,
        "citations_checked": checked,
        "citations_verified": verified,
        "citation_verification_rate": verified / checked if checked else None,
        "cases_with_retrieval_misses": sum(bool(case["missed_expected_ids"]) for case in cases),
        "cases_with_citation_omissions": sum(bool(case["retrieved_but_not_cited_ids"]) for case in cases),
        "cases_with_quote_mismatches": sum(bool(case["quote_mismatch_ids"]) for case in cases),
        "cases_with_unseen_citations": sum(bool(case["citation_not_retrieved_ids"]) for case in cases),
        "correct_abstentions": sum(case["correct_abstention"] for case in cases),
    }
    return {"summary": summary, "cases": cases}, graphs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="JSON case object or array")
    parser.add_argument("--output", type=Path, required=True, help="directory for report.json and graphs.json")
    args = parser.parse_args()
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report, graphs = audit_traces([payload] if isinstance(payload, dict) else payload)
        args.output.mkdir(parents=True, exist_ok=True)
        for name, data in (("report.json", report), ("graphs.json", graphs)):
            (args.output / name).write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"rag_audit: {exc}\n")


if __name__ == "__main__":
    main()
