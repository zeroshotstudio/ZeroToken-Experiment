# ZeroToken benchmark results · o200k_base

Artifact SHA-256 `4e931054d518a0c678534febb18eb2d1c6e58d381bf1fd1767c2a6575405fe64`. 5 independent trials per corpus. Python 3.12.16, SQLite 3.55.0, tiktoken 0.14.0, git version 2.56.1, ripgrep 15.2.0 (rev e89fff89ac), Linux-6.18.64-x86_64-with-glibc2.41.

Medians across trials. Totals across public corpora sum the four projects within each trial first. Tokens count command text and captured output separately. Startup also charges the added instruction once. These are local text counts, not billed tokens. [Method and caveats](../README.md).

## Cumulative CLI workload across four projects

| Tasks per project | Shell tokens | ZT tokens with startup | ZT tokens excluding startup | Shell ms | ZT ms with startup | ZT child CPU ms |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 0 | 3,566 | 0 | 0 | 1,282.8 | 1,280.1 |
| 1 | 77 | 3,800 | 234 | 8.8 | 1,664.1 | 1,648.9 |
| 3 | 654 | 5,041 | 1,475 | 27.5 | 2,224.4 | 2,215.6 |
| 6 | 2,799 | 8,066 | 4,500 | 56.0 | 3,108.6 | 3,099.9 |
| 9 | 3,839 | 9,950 | 6,384 | 84.5 | 4,215.4 | 4,194.1 |
| 12 | 6,135 | 13,175 | 9,609 | 111.4 | 5,192.5 | 5,177.2 |
| 13 | 6,259 | 13,870 | 10,304 | 123.5 | 6,462.0 | 6,436.1 |

Step 0 includes setup, doctor, brief and the managed instruction. Steps 1–12 cycle through path, literal and section queries. Step 13 adds an explicit no-change sync, one edit sync and the same new-line check on both sides.

## Per-project cost through step 13

| Corpus | Shell tokens | ZT tokens | Shell ms | ZT ms | ZT ms min–max |
| --- | --- | --- | --- | --- | --- |
| httpx | 879 | 2,778 | 28.0 | 1,520.9 | 1414.0–2186.5 |
| mkdocs | 573 | 2,329 | 29.8 | 1,548.8 | 1454.1–1694.7 |
| pip | 3,663 | 5,685 | 31.6 | 1,666.7 | 1611.2–1874.8 |
| pydantic | 1,144 | 3,079 | 30.7 | 1,566.2 | 1495.7–1652.6 |

## Initial index and refresh cost by corpus

| Corpus | Paths | Sections | Cache bytes | Cold setup ms | Index inside setup ms | Cold brief alone ms | No-op sync ms | One-edit sync ms | Rehash ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| httpx | 70 | 202 | 274,432 | 110.1 | 24.4 | 96.1 | 78.1 | 124.1 | 81.5 |
| mkdocs | 264 | 77 | 237,568 | 123.3 | 38.0 | 113.5 | 101.0 | 97.7 | 92.7 |
| pip | 572 | 471 | 1,724,416 | 231.3 | 134.1 | 222.8 | 115.5 | 122.8 | 123.3 |
| pydantic | 285 | 360 | 774,144 | 145.5 | 55.1 | 139.7 | 96.3 | 151.1 | 97.7 |
| 1000 | 1,002 | 21 | 417,792 | 184.6 | 105.1 | — | 147.5 | 149.8 | — |
| 10000 | 10,002 | 201 | 3,162,112 | 1,196.1 | 1,072.5 | — | 777.3 | 794.3 | — |

The cold brief uses another fresh cache. Initial index time is a subset of setup. The last two rows, when present, use generated files and fixture hook configuration.

## Component costs on public projects

| Component | Shell tokens | ZT tokens | Shell output tokens | ZT output tokens | Shell ms | ZT ms |
| --- | --- | --- | --- | --- | --- | --- |
| setup | 0 | 1,765 | 0 | 1,717 | 0 | 629.6 |
| doctor | 0 | 1,109 | 0 | 1,041 | 0 | 378.9 |
| brief | 0 | 375 | 0 | 315 | 0 | 310.4 |
| filename | 307 | 896 | 148 | 529 | 38.8 | 1,306.1 |
| literal | 512 | 1,140 | 196 | 600 | 40.9 | 1,287.5 |
| section | 5,316 | 7,573 | 4,776 | 7,061 | 31.4 | 1,271.5 |
| unchanged_sync | 0 | 208 | 0 | 148 | 0 | 406.7 |
| one_edit_sync | 0 | 208 | 0 | 148 | 0 | 500.9 |
| post_edit | 124 | 279 | 50 | 149 | 10.9 | 317.9 |

The instruction adds 316 tokens separately across the four projects.

## Four section requests versus a single full-file read

| Project | Whole file once | Four awk calls | Four ZT section calls | Four ZT calls + startup |
| --- | --- | --- | --- | --- |
| httpx | 13,897 | 612 | 1,178 | 2,069 |
| mkdocs | 779 | 402 | 858 | 1,725 |
| pip | 4,012 | 3,432 | 4,078 | 4,996 |
| pydantic | 88,534 | 870 | 1,459 | 2,350 |

Each section answer matched the independent raw byte span. A whole-file read includes unrelated material and is counted once per file. No assumption is made that agents normally do this.

## Synthetic output and hook fixtures

| Operation | Tokens | Wall ms |
| --- | --- | --- |
| log_full raw | 50,015 | 13.8 |
| log_tail shell | 227 | 16.3 |
| log_run zt | 240 | 98.9 |
| log_lookup shell | 19 | 2.8 |
| log_lookup zt | 89 | 64.3 |
| 1000 warm_query | 50 | 70.6 |
| 1000 expired_query | 50 | 154.4 |
| 1000 hook_start | 85 | 75.2 |
| 1000 hook_allow | 18 | 66.1 |
| 1000 hook_deny | 65 | 75.4 |
| 10000 warm_query | 50 | 75.9 |
| 10000 expired_query | 50 | 802.2 |
| 10000 hook_start | 85 | 94.5 |
| 10000 hook_allow | 18 | 99.8 |
| 10000 hook_deny | 65 | 74.4 |

All log paths preserve exit 7. Hook rows count local command text and wire output, which may never enter the model context. They are separate from advisory CLI totals.

## Follow-up discovery with unique anchors

No input filename or section. Both methods must find the correct file and exact paragraph range of its entire ATX section. Query costs exclude setup for both methods. The baseline uses ripgrep and awk, ZeroToken uses compact search and section.

| Project | Shell tokens | ZT tokens | Shell ms | ZT ms |
| --- | ---: | ---: | ---: | ---: |
| httpx | 238 | 503 | 15.1 | 314.7 |
| mkdocs | 506 | 760 | 18.2 | 288.6 |
| pip | 575 | 874 | 17.9 | 294.9 |
| pydantic | 521 | 807 | 20.6 | 309.4 |
| all | 1,840 | 2,944 | 77.0 | 1,216.8 |
