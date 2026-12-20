# ZeroToken

**Can a local index reduce how much a coding agent has to read?**

I built a SQLite search tool and tested it against focused shell commands. Across 52 tasks on four public Python projects, ZeroToken used **13,870 CLI text tokens**. The shell used **6,259**. That’s **122% more text by token count** for ZeroToken, even though both methods returned the requested answers correctly.

The surprise was what happened after setup. I expected repeated lookups to repay the cost of indexing. **Removing startup entirely still left ZeroToken 65% above the shell.**

[Method](benchmarks/README.md) · [Results](benchmarks/results/o200k_base.md) · [Raw trials](benchmarks/results/0.1.1.json) · [Reproduce](benchmarks/README.md#reproduce) · [MIT licence](LICENSE)

![Across four projects, ZeroToken started at 3,566 tokens and reached 13,870. The shell started at zero and reached 6,259.](benchmarks/figures/cumulative.svg)

*The experiment counted commands, captured output and the added agent instruction using o200k_base. No model was called. API charges, conversation length and end-to-end agent performance remain unmeasured.*

## What I built

A coding agent looking for one decision in a long changelog can easily pull the whole document into context. I wanted it to retrieve just the relevant section, with enough information to verify the source before editing.

ZeroToken indexes paths and documentation in a local SQLite FTS5 database. It splits Markdown at headings, ranks matches with BM25 and returns bounded JSON with line ranges and a file digest. A separate archive keeps verbose command output available for follow-up. The Python CLI runs without a server or third-party packages.

The design rested on two assumptions. Agents would otherwise read a lot of irrelevant text, and the cost of building the index would be the main overhead. The benchmark let me test the second assumption and see how much the first one mattered.

## The experiment

I used pinned source distributions of **HTTPX, MkDocs, pip and Pydantic**. Each trial started with a fresh Git worktree and an empty index per project. Each method had to find four filenames, locate four headings, return four complete sections and find a change after an edit. The baseline used `git ls-files`, `rg` and `awk`.

| Median across five trials, four projects combined | Targeted shell | ZeroToken |
| --- | ---: | ---: |
| Startup alone | 0 tokens | 3,566 tokens |
| First 48 lookups, excluding startup | 6,135 tokens | 9,609 tokens |
| All 52 tasks with refresh, excluding startup | 6,259 tokens | 10,304 tokens |
| **All 52 tasks with startup and refresh** | **6,259 tokens** | **13,870 tokens** |
| Cumulative command time for the full run | 124 ms | 6,462 ms |
| Separate follow-up, 8 unknown-path tasks, excluding startup | 1,840 tokens | 2,944 tokens |

Startup included setup, initial indexing, a diagnostic check, a project summary and one copy of the installed instruction per project. The shell tools were already available. Elapsed time includes process launches. The [full breakdown](benchmarks/results/o200k_base.md#initial-index-and-refresh-cost-by-corpus) separates index construction, cache size, no-change scans and one-file refreshes.

**Did the shell get an unfair head start?** The first workload supplied target paths and headings where needed. In a follow-up, each method got just a unique text fragment and had to locate the file and return the enclosing section. ZeroToken used 60% more tokens there too. These were unambiguous searches. Ranking several plausible answers remains an open question.

**Correctness** · All 300 paired comparisons passed their programmed checks (60 distinct cases × 5 trials). The release also passed [27 automated tests](tests/test_system.py), including the optional MCP check. A [second tokenizer](benchmarks/results/cl100k_base.md) gave the same direction of result, with 13,735 tokens for ZeroToken and 6,209 for the shell on the main workload.

## The comparison that changes the story

For Pydantic’s `HISTORY.md`, reading the whole file once cost **88,534 tokens**. ZeroToken retrieved the four requested sections for **2,350**, including startup. That would make a compelling savings claim if a full read were the only alternative.

Four targeted `awk` calls returned the same sections for **870 tokens**. On the smaller MkDocs README, even reading the entire document once was cheaper than ZeroToken.

![For four sections including startup, awk cost less than ZeroToken on all four projects. ZeroToken beat whole-file reads on Pydantic and HTTPX only. Each panel has its own scale.](benchmarks/figures/sections.svg)

The same pattern appeared in a generated failure log. Printing everything cost 50,015 tokens. ZeroToken preserved the log and returned the tail for 240. Redirecting locally and returning the same tail cost 227. Both preserved the failing exit code.

## Where the overhead came from

**The response format mattered.** Across 16 section reads, the ZeroToken commands themselves were slightly shorter by token count (512 versus 540). Their output was much longer (7,061 versus 4,776). The JSON included headings, hashes, offsets and other metadata alongside the requested text. Those fields support verification and paging, but returning them on every read carries a measurable cost.

**Freshness mattered too.** ZeroToken skips repeat filesystem checks for 1.5 seconds. On a synthetic 10,000-file fixture, the median lookup took 75.9 ms within that window and 802.2 ms once the cooldown expired. Both returned the same path. The deliberate wait is excluded from the measurement.

![Median lookup time before and after the cooldown was 70.6 and 154.4 ms for 1,000 files, and 75.9 and 802.2 ms for 10,000 files.](benchmarks/figures/latency.svg)

## What I’d do differently

I would keep focused shell tools as the default for known targets. I would use ZeroToken selectively when a caller needs a stable section reference, a content check or a retrievable log. **These results give me no reason to force every agent lookup through the index.**

The next experiment would compare a text-only response with the current JSON on the same tasks, then test both in real agent sessions. I’d measure correct task completion, retries, tool calls and actual model usage. A shorter response loses its advantage if the agent has to ask again for missing evidence.

## Run it locally

Use Python 3.11+ with SQLite FTS5. From a checkout, these commands build a standalone executable, create a local cache and retrieve a section of this README. They leave agent instructions and hooks alone.

```sh
python3 -m zerotoken build dist/zerotoken.pyz
python3 -I dist/zerotoken.pyz brief
python3 -I dist/zerotoken.pyz search 'cooldown' --limit 2
python3 -I dist/zerotoken.pyz section README.md 'The experiment'
python3 -m unittest discover -s tests -v
```

The optional MCP check skips when its SDK is absent. The [benchmark guide](benchmarks/README.md#reproduce) covers the pinned inputs, both tokenizers and chart generation. The [design notes](docs/DESIGN.md) describe indexing limits and cache handling. The [installation guide](docs/INSTALL.md) covers optional project integration, hooks, MCP and removal.

**Experimental release 0.1.1** · [MIT](LICENSE)
