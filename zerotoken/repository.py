"""Worktree inventory. Never execute commands supplied by project configuration."""
import hashlib
import json
import os
import re
import stat
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from functools import lru_cache

DENY = (".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build",
        "target", "vendor", ".docindex", ".zerotoken", ".env*", "*.pem", "*.key",
        "*credential*", "*secret*", "id_rsa*", "id_ed25519*", "*.sqlite*", "*.db",
        ".ssh", ".aws", ".npmrc", ".netrc", "*.p12", "*.pfx", "*.log")
DEFAULTS = dict(doc_include=["**/*." + x for x in ("md", "mdx", "rst", "txt")],
                exclude=[], max_bytes=5242880, archive_max_entries=200,
                archive_max_bytes=52428800, ledger_path="CHANGELOG.md",
                ledger_order="last", threshold=16384)
APP_ID = 0x5A544B31


def digest(b):
    return hashlib.sha256(b).hexdigest()


def git(root, *args):
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                           "-C", str(root), *args], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30, check=True).stdout


def discover(folder=None):
    p = Path(folder or ".").resolve(strict=True)
    if not p.is_dir():
        raise ValueError("directory required")
    if folder:
        return p
    for parent in (p, *p.parents):
        if (parent / ".git").exists() or (parent / ".zerotoken/install.json").is_file():
            return parent
    return p


def local(root, name):
    if not name or "\x00" in name or "\\" in name or ".." in name.split("/") or Path(name).is_absolute():
        raise ValueError("unsafe path")
    path = root / name
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved != path:
        raise ValueError("outside worktree or symlink")
    return path


def matches(path, pattern):
    return fnmatchcase(path, pattern) or (pattern.startswith("**/") and fnmatchcase(path, pattern[3:]))


def is_restricted(root):
    """Respect explicit restrictions and pre-existing paired start/stop policies."""
    if (root / ".zerotoken-restricted").exists():
        return True
    path = local(root, ".codex/hooks.json")
    if not path.is_file():
        return False
    try:
        hooks = json.loads(path.read_bytes()).get("hooks", {})
        return all(event in hooks for event in ("UserPromptSubmit", "Stop"))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError("invalid project hook settings") from exc


def profile(root):
    state = local(root, ".zerotoken/install.json")
    if is_restricted(root):
        return "restricted"
    kind = json.loads(state.read_bytes())["profile"] if state.is_file() else "generic"
    if kind not in {"generic", "restricted"}:
        raise ValueError("unrecognised installation profile")
    return kind


def settings(root):
    p = local(root, ".docindex.json")
    config = json.loads(p.read_bytes()) if p.is_file() else {}
    if not isinstance(config, dict) or set(config) - set(DEFAULTS):
        raise ValueError("unsupported .docindex.json option")
    c = DEFAULTS | config
    for key, default in DEFAULTS.items():
        val = c[key]
        if type(val) is not type(default):
            raise ValueError("invalid " + key)
        if isinstance(val, list) and not all(isinstance(x, str) for x in val):
            raise ValueError("invalid patterns")
        if isinstance(val, int) and not 0 < val <= 104857600:
            raise ValueError("invalid limit")
    if c["ledger_order"] not in ("first", "last"):
        raise ValueError("invalid ledger order")
    c["profile"] = profile(root)
    if c["profile"] == "restricted":
        c["doc_include"] = config.get("doc_include", ["README.md", "AGENTS.md", "CHANGELOG.md"])
        c["exclude"] = c["exclude"] + ["*sealed*", "*holdout*", "*evidence*", "*private*",
                                        "*customer*", "*snapshot*", "*backup*", "*export*",
                                        "reports", "logs", "evals", "artifacts", "runs"]
    return c


@lru_cache(maxsize=16384)
def _denied(part, exclusions):
    return any(fnmatchcase(part, pattern) for pattern in DENY + exclusions)


def permitted(name, c):
    low = name.lower()
    exclusions = tuple(p.lower() for p in c["exclude"])
    return not any(_denied(part, exclusions) for part in (*low.split("/"), low))


def inventory(root, c):
    if (root / ".git").exists():
        args = ["ls-files", "-z", "--cached"]
        if c["profile"] != "restricted":
            args.extend(["--others", "--exclude-standard"])
        for raw in sorted(set(git(root, *args).split(b"\0")) - {b""}):
            try:
                yield raw.decode()
            except UnicodeDecodeError:
                continue
    else:
        if c["profile"] == "restricted":
            raise ValueError("restricted profile requires a Git worktree")
        ig = local(root, ".gitignore")
        if ig.is_file():
            patterns = [v.strip().strip("/") for v in ig.read_text().splitlines()
                        if v.strip() and not v.startswith(("#", "!"))]
            c = c | {"exclude": c["exclude"] + patterns}
        def fail(exc):
            raise exc
        for base, directories, files in os.walk(root, onerror=fail):
            def ok(n):
                return permitted((Path(base) / n).relative_to(root).as_posix(), c)
            directories[:] = sorted(n for n in directories if ok(n) and not (Path(base) / n).is_symlink())
            for n in sorted(files):
                if ok(n):
                    yield (Path(base) / n).relative_to(root).as_posix()


def info(root, name, c):
    if not permitted(name, c) or "\\" in name:
        return None
    try:
        p = local(root, name)
        st = p.lstat()
    except (ValueError, FileNotFoundError, RuntimeError):
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    doc = st.st_size <= c["max_bytes"] and any(matches(name, g) for g in c["doc_include"])
    if c["profile"] == "restricted" and not doc and p.suffix.lower() not in (
            ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".sh"):
        return None
    return p, st, doc


def read_checked(p, st):
    with open(p, "rb", opener=lambda path, flags: os.open(path, flags | getattr(os, "O_NOFOLLOW", 0))) as f:
        data = f.read(st.st_size + 1)
        after = os.fstat(f.fileno())
    if (after.st_ino, after.st_mtime_ns, len(data)) != (st.st_ino, st.st_mtime_ns, st.st_size):
        raise ValueError("document changed during read, retry sync")
    return data


def sections(path, body):
    lines = body.splitlines(keepends=True)
    starts = []
    fence = None
    front = lines and lines[0].strip() == "---" and any(
        l.strip() in ("...", "---") for l in lines[1:])
    if PurePosixPath(path).suffix.lower() in (".md", ".mdx"):
        for i, line in enumerate(lines):
            if front:
                if i and line.strip() in ("---", "..."):
                    front = False
                continue
            if fence:
                if re.fullmatch(" {0,3}" + fence[0] + "{%d,}\\s*" % len(fence), line):
                    fence = None
                continue
            m = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)", line)
            if m and not (m[1][0] == "`" and "`" in m[2]):
                fence = m[1]
                continue
            m = re.match(r"^ {0,3}(#{1,6})(?=\s|$)(.*)", line)
            if m:
                starts.append((i, len(m[1]), re.sub(r"\s+#+\s*$", "", m[2]).strip()))
    if not starts:
        starts.append((0, 0, "(root)"))
    elif starts[0][0]:
        starts.insert(0, (0, 0, "(preamble)"))
    stack = []
    for n, (start, level, title) in enumerate(starts):
        end = starts[n+1][0] if n+1 < len(starts) else len(lines)
        while stack and stack[-1][0] >= level:
            stack.pop()
        if level:
            stack.append((level, title))
        trail = " > ".join(v for _, v in stack) or title
        yield n, title, trail, level, start + 1, end, "".join(lines[start:end])
