# SearchAtlas RAG Audit

面向中文知识库问答的离线审计工具。读取 Agent 已记录的检索轨迹，生成
SearchAtlas 兼容的证据图，并逐题检查预期条款有没有被召回、有没有被引用、
所引文字能否追溯到检索原文。

## 快速体验

需要 Python 3.10 或更高版本。安装完成后，轨迹审计和证据图评估无需联网或 API Key。

```sh
python -m pip install -e .
python -m searchatlas.rag_benchmark --input examples/chinese_rag_benchmark.json --output local-output/chinese-rag-benchmark
python -m searchatlas.rag_audit --input examples/chinese_rag_traces.json --output local-output/chinese-rag
python -m searchatlas.evaluation diagnostics --input local-output/chinese-rag/graphs.json --output local-output/chinese-rag/diagnostics.json
python -m unittest discover -s tests -v
```

## 100 题离线评测

评测集包含 36 条虚构企业制度和 100 道标注题，其中单证据题 60 道、双证据题 25 道、
无答案题 15 道。两种策略使用相同语料、题目、Top-5 和引用阈值，分别运行原始 BM25
和同义词扩展后的 BM25。运行会生成逐题报告和两份证据图。

| 指标 | BM25 | BM25 加查询扩展 |
| --- | ---: | ---: |
| Recall@5（85 道可回答题） | 94.71% | 98.82% |
| 全部证据进入 Top-5（85 题） | 79/85 | 83/85 |
| 引用召回率（85 题） | 88.24% | 93.53% |
| 正确拒答（15 道无答案题） | 0/15 | 0/15 |

当前分数阈值无法有效拒答。结果来自项目自建的合成题集与离线抽取式流程。
仓库另附 200 条合成轨迹，用于检查引文不符、未知引用等诊断分支。

[评测协议与结果解释](docs/rag-benchmark.md)

[输入协议与读数说明](docs/rag-audit.md) · [上游仓库](https://github.com/DukeNLP/SearchAtlas)

本项目基于 DukeNLP/SearchAtlas 的
[`c7fca1b`](https://github.com/DukeNLP/SearchAtlas/tree/c7fca1bba1ce6ee23552c74ab47e77b883ebf491)
开发，沿用 [Apache-2.0](LICENSE) 和 [第三方声明](THIRD_PARTY_NOTICES.md)。
中文轨迹审计命令、100 题评测集、基线比较和相应测试是本项目新增部分。原作者和论文见下文。

---

# SearchAtlas 上游项目说明

Code for [SearchAtlas: Analyzing Agentic Search Strategies via Evidential Query Graphs](https://arxiv.org/abs/2609.10901),
accepted to **Findings of EMNLP 2026**.

Build evidence-dependency query DAGs and evaluate interpretable search-process diagnostics.
The package includes a DAG builder, an offline evaluator, a local MCP server, examples, and tests.

**New: MCP support for Codex and Claude Code.** Turn supported search logs into
evidence graphs from your coding assistant. Build DAGs, explore query dependencies
and answer-support paths, and evaluate search-process diagnostics. CLI backends
use your existing CLI login—no separate API key required; account usage limits apply.

[Get started with MCP](#use-from-an-mcp-client) · [Full MCP guide](docs/mcp.md)

[![Figure 1: SearchAtlas turns a raw search trajectory into an evidence-dependency DAG through parsing, query attribution, parent pruning, and answer grounding.](assets/figure1.png)](assets/figure1.png)

*Figure 1 from the paper: making query dependencies and answer-supporting evidence explicit. Click the image to view it at full resolution.*

## Installation

Python 3.10 or newer is required.

```sh
python -m pip install -e .             # Offline evaluation
python -m pip install -e '.[builder]' # Also install model API support
python -m pip install -e '.[mcp]'     # Local MCP server + CLI inference
```

## Build a DAG

Set `OPENAI_API_KEY` in your environment. `OPENAI_MODEL` selects the attribution
model, and `OPENAI_BASE_URL` optionally selects a compatible endpoint.

```sh
python -m searchatlas.builder --agent tydp --input examples/synthetic_trace.json --output local-output/graph.json --task-ids Example-1
```

This previews the command. Add `--execute` to make model calls and save the graph.
`--agent` selects the input adapter, not the attribution model.

Inputs contain `task_id`, `question`, and `messages` (or `trajectory`). Supported
logs encode search/visit actions using `<tool_call>` JSON or `<use_mcp_tool>` XML,
with tool results as user messages. See [the fictional example](examples/synthetic_trace.json).
Each issued search becomes a query node; page visits supply evidence to queries.

Useful options:

- `--q0-mode rule` uses lexical constraint rules; `--q0-mode llm` enables LLM-assisted units.
- `--keep-tool-result K` sets Miro tool-result visibility; the default is 5, and `-1` retains all earlier results.
- `--debug-report-dir DIR` enables detailed text reports; they are off by default.
- `--help` lists all options.

The builder uses spaCy lemmas if `en_core_web_sm` is installed, otherwise built-in
normalization. Keep this dependency choice fixed when comparing runs.

### Use Codex CLI or Claude Code instead of an API key

With the selected official CLI installed and logged in, choose `--backend codex_cli`
or `--backend claude_cli`. Both run the same builder and evidence checks:

```sh
python -m searchatlas.builder --backend codex_cli --agent tydp --input examples/synthetic_trace.json --output local-output/graph.json --task-ids Example-1 --execute
```

`--model` optionally selects a model supported by that CLI. Otherwise its default
applies. SearchAtlas launches fresh non-interactive CLI sessions; it does not reuse
the current chat. Usage counts against the selected CLI account's applicable
limits and plan. The API backend remains the default and is unchanged.

## Use from an MCP client

After installing `.[mcp]`, register the local server in Codex or Claude Code.
Replace the paths with your Python environment and the directory containing your
selected inputs:

```sh
codex mcp add searchatlas -- /absolute/path/to/venv/bin/python -m searchatlas.mcp --workspace /absolute/path/to/workspace --backend codex_cli
claude mcp add --transport stdio searchatlas -- /absolute/path/to/venv/bin/python -m searchatlas.mcp --workspace /absolute/path/to/workspace --backend claude_cli
```

Once connected, ask your assistant to work with a supported trace, for example:

> Analyze `examples/synthetic_trace.json`, task `Example-1`, using the `tydp`
> adapter. Build its DAG, inspect which queries support the answer, and summarize
> the topology and prior-knowledge diagnostics.

With SearchAtlas connected, you can:

- **Build DAGs in the background:** start an analysis, check its status, or cancel it.
- **Explore the evidence structure:** inspect query nodes, dependency edges, and
  answer-support sets from the conversation.
- **Evaluate saved graphs offline:** compute diagnostics and, with a supplied
  reference DAG, edge precision, recall, and F1 without model calls.

The five tools are `start_analysis`, `get_analysis_status`, `get_analysis_result`,
`cancel_analysis`, and `evaluate_graph`. Graph details and diagnostics are returned
in pages. The server runs locally; construction sends selected trace evidence to
the configured model provider.

Constraint grounding needs supplied constraint annotations; without them those
metrics are undefined. See [MCP setup, annotation inputs, and authentication](docs/mcp.md).
Codex CLI has passed a live build-and-evaluate check; Claude Code live-provider
validation is pending.

## Evaluate DAGs

The evaluator needs no API key or model calls. Generate fictional fixtures to try it:

```sh
python examples/make_evaluation_demo.py --output local-output/demo
python -m searchatlas.evaluation diagnostics --input local-output/demo/graphs.json --annotations local-output/demo/constraints.json --output local-output/demo/metrics.json
python -m searchatlas.evaluation reconstruction --predictions local-output/demo/graphs.json --references local-output/demo/references.json --output local-output/demo/reconstruction.json
python -m searchatlas.evaluation outcomes --input local-output/demo/metrics.json --labels local-output/demo/labels.json --regime sequential --topology answer_backbone_concentration --grounding backbone_constraint_share --pk-risk pk_answer_edge --output local-output/demo/outcomes.json
```

- `diagnostics`: topology, constraint coverage, PK reliance, and support-node sets.
- `reconstruction`: per-DAG and macro P/R/F1, including edge-type results.
- `outcomes`: within-agent held-out AUC/AP, module ablations, and auxiliary threshold accuracy/F1.

The evaluator accepts builder outputs and caller-provided annotations. Primary-path
and direct-frontier coverage are named separately; select the intended metric scope
when computing outcome associations. See [input schemas and metric definitions](docs/evaluation.md).
The demo is hand-designed synthetic data, not an experimental result.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests run offline using synthetic inputs and fixed model responses.

## Release and privacy

This is an updated implementation; benchmark data, research DAGs, and human labels
are not bundled. See [evaluation scope](docs/evaluation.md#release-scope) for numerical reproduction requirements.

Keys are read from environment variables; `.env.example` is a blank template, not
an automatically loaded configuration. Graphs, terminal output, and enabled debug
reports can contain input text and URLs—review generated files before sharing.

## License

[Apache-2.0](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for dependencies.

## Citation

If you use SearchAtlas in your research, please cite our paper:

```bibtex
@misc{sang2026searchatlas,
  title         = {{SearchAtlas}: Analyzing Agentic Search Strategies via Evidential Query Graphs},
  author        = {Sang, Jiacheng and Li, Mengyuan and Chen, Sanxing and Huang, Yukun and Feng, Yu and Dhingra, Bhuwan},
  year          = {2026},
  eprint        = {2609.10901},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CL},
  note          = {Accepted to Findings of EMNLP 2026},
  url           = {https://arxiv.org/abs/2609.10901}
}
```
