# ZeroToken v0.1.1 benchmarks

**No general savings demonstrated.** The current CLI returned correct results but took more time and generated more command and response text than focused shell tools. It reduced text when the comparison was reading certain long documents in full or printing an entire test log. That is a narrower finding.

[Primary results](results/o200k_base.md) · [Second tokenizer](results/cl100k_base.md) · [Raw CLI data](results/0.1.1.json) · [Raw discovery data](results/0.1.1-discovery.json)

Tested 20 December 2026 on Linux. Both result files identify the measured standalone executable by SHA-256. Build it from this checkout and verify the digest against [run.py](run.py). The benchmark harness is separate from the measured runtime. All inputs were public distributions or generated fixtures. No model calls were made.

## What we measured

Five fresh worktrees per project, one fixed task set per worktree. Four distributions, 13 paired checks each, giving 52 cases repeated five times. Eight additional anchor-only cases were run five times. All 300 paired comparisons passed their programmed correctness checks. Repetition measures variation in runtime, not diversity of questions.

| o200k_base measurement | Targeted tools | ZeroToken |
| --- | ---: | ---: |
| 48 queries before the edit, excluding startup | 6,135 | 9,609 |
| 52 checks including explicit refresh, excluding startup | 6,259 | 10,304 |
| Same 52 checks with initial setup, checks, orientation and instructions | 6,259 | 13,870 |
| Median cumulative child wall time for the last row | 124 ms | 6,462 ms |
| Separate follow-up with 8 unknown-path anchors, excluding startup | 1,840 | 2,944 |

Across the four projects, the setup sequence added 3,566 tokens at the median. Eliminating its cost would still leave more text for these tasks. The excess persisted at every measured checkpoint. A longer run with different tasks could produce a different outcome.

**Two counterexamples matter.** Four sections of Pydantic's history cost 2,350 tokens with startup against 88,534 for reading that file once. Targeted awk cost 870. For the shorter MkDocs README the same four-section procedure cost 1,725 against 779 for the full file and 402 with awk. No single percentage describes those comparisons.

## Test design

- Each trial starts from four pinned PyPI source distributions as data, each checked against the archive SHA-256 in [corpus.py](corpus.py). They are [HTTPX 0.28.1](https://pypi.org/project/httpx/0.28.1/#files), [MkDocs 1.6.1](https://pypi.org/project/mkdocs/1.6.1/#files), [pip 25.2](https://pypi.org/project/pip/25.2/#files) and [Pydantic 2.11.7](https://pypi.org/project/pydantic/2.11.7/#files). These are distribution snapshots. Their contents can differ from development repos.
- [run.py](run.py) starts each trial with an empty private cache in a temporary Git repository. The public-project profile uses advisory mode. Setup includes the initial scan, index build and integrity check. Doctor and brief are additional commands in the first-use sequence. The alternate cold brief uses a separate fresh cache. There is no assumption of a cold operating-system page cache.
- Each project uses four filename lookups, four literal heading lookups, four complete level-two section reads and one lookup after a controlled edit. Paths and headings are supplied to both methods. Git ls-files, ripgrep and awk are the targeted baselines. Method order alternates by step and trial. Gold checks compare matching sets, numbered lines, complete section text and source hashes directly to the fixture. The section comparison includes children. The final step charges an explicit unchanged scan and a one-document sync. Rehash, uninstall, standalone cold brief and full-file references are diagnostic rows outside the cumulative total.
- [discovery.py](discovery.py) is a follow-up designed after the primary test. Each hand-picked anchor occurs once. Neither command sequence gets a file or heading initially. The first call finds the anchor. The second uses its path plus the returned line or section ID to read the enclosing section. Both sides must return the same path and entire section text. This tests deterministic anchor discovery. It does not evaluate ambiguous questions, BM25 ranking quality or agent reasoning.
- One synthetic command emits 5,000 status lines and one failure then exits 7. Raw stdout, local redirection with a 640-byte tail, and the archive wrapper are measured separately. Both bounded paths return the same tail and preserve exit 7. A second lookup must include the same failure. Costs exclude setup in this separate test.
- Two synthetic fixtures start with 1,000 or 10,000 files, one short Markdown document per 50 paths. Setup adds two indexed paths. After three hook checks, the same lookup runs twice with a 1.6-second wait in between. The wait is excluded. Synthetic hook payloads use the CLI directly. Live client activation and agent-visible hook overhead are unverified.

## Accounting and limitations

Tokenize each shell-rendered command (Python shlex.join), stdout and stderr independently with tiktoken 0.14.0 encode_ordinary. Count the managed instruction once per project. These are exact counts of those selected strings under the named encodings. Real clients may use a different serialization, cache prefixes, hide setup output, truncate or replay history. Counts do not include hidden prompts, MCP schemas, model responses, shell session framing, tool-call wrappers or external API prices. Command tokens and result tokens are different billing categories. Never convert these numbers directly to a dollar claim.

Elapsed time measures process invocation through capture using perf_counter_ns. It includes interpreter start, I/O and waits, and excludes parent-side checks, tokenization, package acquisition, source build, fixture preparation and think time. CPU is the change in child user plus system CPU. Cache size sums bytes on disk once setup exits, excluding the executable and transient peak usage. Timings are local observations from one shared Linux environment. Compare versions back to back on the same machine. Trial medians are computed from totals, so component medians may not sum exactly.

The main CLI workload and the separate follow-up produced 1,000 command observations including administrative and synthetic controls. JSON retains commands, status, content digests, counts, CPU and wall times. No captured source passages are stored. Test failures abort a run. Re-execute to check content from the pinned archives. Whole-file reads can include more information than requested, so present them as a separate reference. Never substitute them for the targeted baseline.

## Reproduce

Use Python 3.11+ with SQLite FTS5, Git, ripgrep, POSIX awk and sh on Linux. Only this benchmark needs tiktoken. The first run downloads encoding data and pinned source archives. Use a disposable directory outside the checkout for outputs. Commands below run from the project root.

```sh
OUT="$(mktemp -d)"
python3 -m venv "$OUT/venv"
. "$OUT/venv/bin/activate"
python3 -m pip install -r benchmarks/requirements.txt
python3 -m zerotoken build "$OUT/zt.pyz"
python3 benchmarks/run.py "$OUT/zt.pyz" "$OUT/main.json"
python3 benchmarks/discovery.py "$OUT/zt.pyz" "$OUT/discovery.json"
python3 benchmarks/report.py "$OUT/main.json" o200k_base "$OUT/discovery.json"
python3 benchmarks/report.py "$OUT/main.json" cl100k_base "$OUT/discovery.json"
python3 benchmarks/compare.py benchmarks/results/0.1.1.json "$OUT/main.json"
python3 benchmarks/charts.py "$OUT/main.json" "$OUT/figures"
```

To redraw the published figures without rerunning the benchmark, use `python3 benchmarks/charts.py benchmarks/results/0.1.1.json "$OUT/figures"`.

For offline corpus access pass `--archives DIR` with the original four tarballs and cache the tiktoken encodings separately. Use `--quick` on run.py for a smoke check only. For a new release pass the reviewed candidate digest via `--expected-artifact SHA256` to both test programs. Keep the same harness and inputs, rerun the previous artifact on the same host and compare both outputs. The comparison rejects inconsistent corpus trees, command sets, tokenizer versions or fewer than three complete trials. Preserve all failures and raw records. Do not silently change a workload to improve a result.

## Publication criteria

A defensible agent-savings claim needs an additional paired end-to-end evaluation. Fix model, client, task, starting revision and tool access. Randomise the order, start clean sessions, retain input, cached input, output, tool-call totals, retries, elapsed time and independent correctness evidence. Include setup and real hook traffic at observed frequencies. Publish regressions and disallow a savings claim when an answer drops required evidence. No such model-level evaluation has been run here.
