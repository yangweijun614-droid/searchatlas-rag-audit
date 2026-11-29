# 中文 RAG 轨迹审计

把上游 Agent 的检索事件整理成 UTF-8 JSON。文件可以是一个对象，也可以是对象数组。
每条记录表示一次完整运行，同一道题的不同策略使用不同的 `case_id`。

```json
{
  "case_id": "travel-01",
  "question": "北京住宿限额是多少？",
  "queries": [{
    "id": "search",
    "query": "北京 住宿 限额",
    "hits": [{"id": "hotel-bj", "text": "北京住宿按每人每晚不超过600元报销。"}]
  }],
  "answer": "北京住宿按每人每晚不超过600元报销。",
  "citations": [{"id": "hotel-bj", "quote": "每人每晚不超过600元", "query_id": "search"}],
  "expected_ids": ["hotel-bj"],
  "abstained": false
}
```

- `queries` 按执行顺序记录查询。`hits` 保留每次检索实际提供给 Agent 的 Top-K
  顺序。可用 `depends_on` 声明该查询使用了哪些更早查询的结果，值为查询 ID 数组。
- `citations` 记录回答实际声明的段落 ID 和引文。`query_id` 可指定引用来自哪次
  查询。省略时，只要引文逐字出现在相同 ID 的候选段落内，就为所有匹配查询记录支持边。
  这些边表示证据可追溯性，实际因果归因需要更细的记录。
- `expected_ids` 是每道题人工标注的预期证据。无答案题标注为空数组，并用
  `abstained` 记录 Agent 是否拒答。引用文本按连续原文校验，段落与引文均忽略首尾空白。

| 字段 | 判定条件 |
| --- | --- |
| `missed_expected_ids` | 所有检索轮次的候选中都没有这个预期证据。 |
| `retrieved_but_not_cited_ids` | 候选中有该预期证据，答案的引用列表没有声明该 ID。 |
| `quote_mismatch_ids` | 在允许的检索轮次找到了该段落 ID，但引用文字与原文不符。 |
| `citation_not_retrieved_ids` | 在允许的检索轮次找不到引用指向的段落。 |
| `verified_outside_expected_ids` | 原文可以验证，段落 ID 在标注集合之外，可用于人工复核。 |

`macro_trace_recall` 先计算每条有标注证据的轨迹在所有轮次里找回多少预期 ID，
再对这些轨迹取平均。它衡量整条轨迹的累积召回。`citation_verification_rate`
以引用条数为分母，核对的是逐字引文是否真实出现在检索原文。分母为空时输出
`null`。需要验证引文是否真的能支持完整答案时，还需逐条标注或复核语义。

报告可能含问题、回答和引用元数据。仓库内的演示只包含虚构制度，自有轨迹适合在本地运行。

演示轨迹集 `examples/chinese_rag_traces.json` 由 `examples/generate_traces.py` 生成（固定种子 20261129，200 条，覆盖未召回、漏引用、引用不符、引用无来源、正确拒答等场景），可重新生成。
