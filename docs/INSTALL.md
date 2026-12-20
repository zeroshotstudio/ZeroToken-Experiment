# Project installation and verification

Build once from a trusted ZeroToken checkout with `python3 -m zerotoken build dist/zerotoken.pyz`. Set `ZT` to the absolute path of that file. From the target project root, start with a preview and review the proposed changes before applying them.

```sh
python3 -I "$ZT" setup --mode advisory --dry-run
python3 -I "$ZT" setup --mode advisory
python3 -I .zerotoken/zerotoken.pyz doctor --check
python3 -I .zerotoken/zerotoken.pyz tree --depth 2 --limit 20
```

To remove the integration, run `python3 -I "$ZT" uninstall` from the target root. For a development environment, install a reviewed checkout with `python3 -m pip install .`. The console commands `zerotoken` and `docindex` are aliases. Pin the reviewed revision when adopting the tool in a reusable template.

## Choose a policy

| Command after the launcher | Result |
| --- | --- |
| `brief` | Read-only with respect to project files. Builds a private cache. |
| `setup --mode advisory` | Installs a local executable and short instruction. Preserves hook configuration. |
| `setup --mode warn --agents codex` | Emits guidance for recognised operations where supported. |
| `setup --mode enforce --agents codex,claude,antigravity` | Adds client hooks in a compatible Git project. Review trust in each targeted host. |
| `uninstall` | Removes owned additions, retaining the cache. Use this before changing version or policy. |

Run setup with `--dry-run` first. Use `--expect-sha256 HEX` to verify the zipapp against a trusted digest. The default profile picks advisory for non-Git directories, for no detected clients, and for restricted projects. Otherwise it selects enforcement for detected clients. Name clients explicitly if auto-detection misses a host. Do not select automatic enforcement where project policy conflicts.

The installer writes a private worktree copy to `.zerotoken/zerotoken.pyz` with local state and a directory-level Git ignore file. It merges a marked instruction into AGENTS.md, a root AGENTS.override.md when present, and CLAUDE.md where applicable. It retains existing user instructions. Review nested overrides, client instruction budgets and imports separately. Review the diff before sharing changes. Re-run setup after cloning to provision the ignored executable. Remove this installation before switching to a branch where the policy differs.

### Client adapters

| Client | Configuration | Expected signal |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/hooks/) | .codex/hooks.json | Review with /hooks. Startup context, Bash and supported function tool checks. |
| [Claude Code](https://code.claude.com/docs/en/hooks) | .claude/settings.json | Check trusted project hooks. Startup, Bash, Read and Glob. |
| [Antigravity](https://antigravity.google/docs/hooks/) | .agents/hooks.json | Native startup steps and native tool decisions. |

Hooks require a POSIX-compatible command environment with python3 and Git. Confirm actual support in the installed client. Hook responses were tested with fixtures. A fresh trusted session is required to prove activation. No trust bypass, global hooks or Git pre-commit hooks. Existing JSON settings may be reformatted. A conflict or drift needs review. Uninstall refuses to delete modified managed content.

SessionStart sends compact cached counts. PreToolUse recognises simple unbounded commands such as `rg --files` and whole reads of large indexed docs. It leaves targeted grep, source inspection, instructions, tests and ordinary Git operations alone. Complex shell expressions, alternative tool shapes and unsupported clients can evade these checks. Errors can fail open. A hook is a cost control, never a security boundary. A user can remove the managed configuration with uninstall. Existing external policy still applies.

**Restricted projects** allow advisory mode only. A `.zerotoken-restricted` marker or a `.codex/hooks.json` configuration containing both UserPromptSubmit and Stop events selects this policy automatically. You can also use `setup --profile restricted --mode advisory`. Keep existing checks in place. See the [indexing rules](DESIGN.md#project-settings) before enabling the profile.

## Copy-ready agent request for an existing project

> Install ZeroToken as a project-local development dependency at the approved pinned revision. Review the effective repository instructions, sensitivity boundaries, existing hooks and skill validators first. Preserve existing settings and work. Start with a dry run. Prefer advisory when policy is restrictive or unknown. Enable enforcement only on compatible intended clients. Respect any advisory-only policy. Never grant trust for me. Run setup, doctor --check, a real indexed lookup, the existing affected checks and a second identical setup. Verify the installed digest. Prove uninstall in a disposable copy. In a trusted client verify the startup summary, denial of a broad listing, successful indexed alternative and permitted scoped grep. Report the checklist below with evidence, pending user actions and rollback. Do not push or modify unrelated systems.

## Acceptance checklist

Use PASS, FAIL, PENDING or N/A with evidence. A doctor result confirms local checks only.

- [ ] Source commit, artifact digest, Python and linked SQLite versions recorded
- [ ] Existing work, permissions and required instructions preserved
- [ ] Private cache outside worktree, content scope and exclusions checked
- [ ] Effective instruction and project profile confirmed
- [ ] Tree, files, search and section verified against live lines and raw digest
- [ ] Sync, change, deletion and stale hash rejection tested
- [ ] Archive volume, failure exit and redaction tested on synthetic output
- [ ] Installer rerun clean, uninstall and recovery verified on a copy
- [ ] Existing tests and hook validators still pass
- [ ] Per client, trust, startup, denial, alternative and permitted read verified
- [ ] Optional MCP tool list and one result tested when enabled
- [ ] Accuracy, bytes, latency and available model usage compared with existing practice
- [ ] Remaining limitations, exact recovery command and changes reported

## Optional local MCP

Install the `mcp` extra in a dedicated environment. Use the absolute path to that environment's zerotoken executable as the stdio command and `["--root","/absolute/path/to/project","mcp"]` as its arguments. The server fixes its worktree at launch. It exposes brief, tree, files, search, toc, recent, section, sync and three archive tools. It has no shell runner, installer or arbitrary DB selector. Give access only to trusted users of this project. A read-only cache prevents writes. Archive contents remain retrievable by an authorised client.
