# Retrieval contract and limits

The filesystem is authoritative. SQLite is a rebuildable document and filename index plus a separate short-lived output archive. The default path is under XDG_CACHE_HOME or ~/.cache, keyed by the canonical worktree. See doctor for the exact path. Use a private local volume. A custom DB must be outside the project. Set ZEROTOKEN_JOURNAL=delete on storage unsuitable for WAL. Read-only mode requires a usable SQLite snapshot and any required sidecars. Do not copy a live WAL file piecemeal. Use SQLite backup and a clean DELETE-mode snapshot.

## Project settings

Optional .docindex.json example for generic projects.

```json
{
  "doc_include": ["README.md", "docs/**/*.md", "docs/*.md", "CHANGELOG.md"],
  "exclude": ["internal", "exports", "*.private.md"],
  "max_bytes": 5242880,
  "threshold": 16384,
  "archive_max_entries": 200,
  "archive_max_bytes": 52428800,
  "ledger_order": "last"
}
```

Globs match relative POSIX paths and exclusion components. The default docs are md, mdx, rst and txt. Source content stays out of the index. Git discovery includes tracked and non-ignored untracked files. Tracked files can match a later ignore rule. Non-Git fallback recognises basic root ignore patterns only. Built-in exclusions skip common credentials, generated folders and links. Review scope before indexing sensitive projects. Filename heuristics cannot identify all private content.

The restricted profile requires Git. It selects tracked files only, limits source paths to selected extensions and defaults to README.md, AGENTS.md and CHANGELOG.md for document text. An explicit `doc_include` replaces that list. Additional exclusions apply even to tracked files. Check the effective scope in a reviewed checkout.

## Freshness and reads

Queries normally check for changes with a 1.5-second cooldown. Changes in Git HEAD or settings invalidate the cooldown. The writer holds a transaction during refresh, so large worktrees can cause contention. A cache miss or questionable result warrants explicit sync. Unchanged size and modification time can hide a change. Use sync --verify for a full content check, or sync --full for a derived-data rebuild. Full rebuild retains archives. Never trust a snapshot alone for edits. Use verify with the exact returned SHA-256 and reread the target if a check fails.

External-content FTS5 indexes use numeric row IDs and triggers. Filename terms include underscore and camel-case splits. BM25 ranks document path, heading, ancestry and body. Quoted phrases and trailing stars support token and prefix search. Punctuation is tokenised. Use --literal for a case-sensitive substring check on candidates, or --compact for individual matching lines. These are not exhaustive substring scans. Long excerpts may be clipped. Duplicate headings need a section number. Markdown support covers ATX headings, backtick and tilde fences, preambles and plain roots. TXT and RST are plain text. Recent follows physical section order, not date parsing or proof of recency. Always check the current authoritative record.

## Output handling

Only archive non-sensitive output. The wrapper executes an explicit argument vector locally, merges stdout and stderr, and returns a short tail, entry ID and exit code. The optional redaction of common labels is incomplete. Never use secrets as references or feed credentials, customer records or sealed evaluations into the archive. Count and size limits apply to retained UTF-8 payload. SQLite allocated pages, WAL and FTS occupy additional space. Deletion is not secure erasure. Uninstall leaves the cache intact. To discard it, close clients and remove only the private project cache directory shown by doctor after checking its identity. An explicit custom DB may share its parent with other data.
