"""Install the same standalone zipapp in every checkout, without a service."""
import io
import json
import os
import shutil
import stat
import tempfile
import zipfile
import zipimport
from pathlib import Path

from . import __version__
from .repository import digest, is_restricted, local, profile

APP = ".zerotoken/zerotoken.pyz"
STATE = ".zerotoken/install.json"
LAUNCH = "python3 -I " + APP
CLIENTS = {"codex":".codex/hooks.json","claude":".claude/settings.json","antigravity":".agents/hooks.json"}
BLOCK = """<!-- zerotoken:start -->
Use scoped grep for known IDs. For discovery run `python3 -I .zerotoken/zerotoken.pyz`
from root with `files`, `search`, `section` or `recent`. Verify live bytes before edits.
On a miss sync, then use scoped reads. Keep required reads and the approved archive.
<!-- zerotoken:end -->"""


def package():
    if isinstance(__loader__, zipimport.zipimporter):
        return Path(__loader__.archive).read_bytes()
    base = Path(__file__).parent
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        def add(name, data):
            z.writestr(zipfile.ZipInfo(name),data)
        add("__main__.py", b"from zerotoken.cli import main\nmain()\n")
        for name in ("__init__", "__main__", "archive", "cli", "hooks", "index", "mcp_server",
                     "repository", "setup"):
            add("zerotoken/"+name+".py", (base/(name+".py")).read_bytes())
    return out.getvalue()


def atomic(path, content):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(content)
        if path.exists():
            os.chmod(tmp,stat.S_IMODE(path.stat().st_mode))
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def edit(root, changes):
    written = []
    try:
        for name,(before,after) in changes.items():
            path = local(root,name)
            if (path.read_bytes() if path.exists() else None) != before:
                raise ValueError("concurrent edit in "+name)
            if after is None:
                path.unlink()
            else:
                atomic(path,after)
            written.append((path,before))
    except Exception:
        for path,old in reversed(written):
            if old is not None:
                atomic(path,old)
            else:
                path.unlink(missing_ok=True)
        raise


def handler(client):
    command = 'python3 -IB "$(git rev-parse --show-toplevel)/'+APP+'" hook '+client
    h = {"type":"command","command":command,"timeout":5}
    start = [h] if client=="antigravity" else [{"hooks":[h]}]
    matcher = ("run_command|read_file|find_by_name" if client=="antigravity"
               else "^(Bash|Read|Glob|read_file|mcp__.*__read_(text_)?file)$")
    return {"SessionStart":start, "PreToolUse":[{"matcher":matcher, "hooks":[h]}]}


def merge(data, client, remove=False):
    obj = json.loads(data or b"{}")
    if not isinstance(obj,dict):
        raise ValueError("unexpected settings format")
    rules = handler(client)
    if client == "antigravity":
        if remove:
            if obj.get("zerotoken") != rules:
                raise ValueError("modified hook")
            del obj["zerotoken"]
        else:
            if "zerotoken" in obj and obj["zerotoken"] != rules:
                raise ValueError("existing zerotoken hook")
            obj["zerotoken"] = rules
    else:
        hooks = obj.setdefault("hooks",{})
        if not isinstance(hooks,dict):
            raise ValueError("unexpected hooks format")
        for event,groups in rules.items():
            current = hooks.setdefault(event,[])
            if not isinstance(current,list):
                raise ValueError("unexpected event format")
            if remove:
                current.remove(groups[0])
                if not current:
                    del hooks[event]
            elif groups[0] not in current:
                if APP in json.dumps(current):
                    raise ValueError("conflicting hook")
                current.extend(groups)
        if not hooks:
            obj.pop("hooks")
    return (json.dumps(obj,indent=2,ensure_ascii=False)+"\n").encode()


def inspect_install(root):
    st = local(root,STATE)
    if not st.exists():
        return dict(installed=False)
    state = json.loads(st.read_bytes())
    app = local(root,APP)
    drift = []
    if not app.exists() or digest(app.read_bytes()) != state["sha256"]:
        drift.append(APP)
    if is_restricted(root) and state["mode"]!="advisory":
        drift.append("protected policy")
    expected = ["AGENTS.md", *[CLIENTS[k] for k in state["clients"]]]
    for name in sorted(set(state["managed"]) | set(expected)):
        path = local(root,name)
        if not path.exists():
            drift.append(name)
        elif name.endswith(".md"):
            if path.read_text().count(BLOCK)!=1:
                drift.append(name)
        else:
            client = next(k for k,v in CLIENTS.items() if v==name)
            try:
                merge(path.read_bytes(),client,remove=True)
            except (ValueError, KeyError, TypeError):
                drift.append(name)
    return dict(installed=True,drift=drift,live_enforcement="unverified",**state)


def setup(root, requested="auto", mode="auto", agents="auto", dry=False, expect=None):
    old = inspect_install(root)
    kind = profile(root) if requested=="auto" else requested
    if is_restricted(root) and kind!="restricted":
        raise ValueError("restricted project settings")
    blob = package()
    sha = digest(blob)
    if expect and expect != sha:
        raise ValueError("artifact hash differs from requested pin")
    if agents=="auto":
        clients = sorted(k for k,v in CLIENTS.items() if (root/v).parent.is_dir()
                         and (k!="antigravity" or (root/v).is_file()))
        if shutil.which("codex") and "codex" not in clients:
            clients.append("codex")
        if shutil.which("claude") and "claude" not in clients:
            clients.append("claude")
        clients = sorted(set(clients))
    else:
        clients = sorted(set(agents.split(",")))
    if not set(clients) <= set(CLIENTS):
        raise ValueError("unknown agent")
    if mode=="auto":
        mode = old.get("mode") or ("advisory" if kind=="restricted" or not clients or not (root/".git").exists() else "enforce")
    if kind=="restricted" and mode!="advisory":
        raise ValueError("restricted profile permits advisory only")
    if mode!="advisory" and (not clients or not (root/".git").exists()):
        raise ValueError("hooks require a Git checkout and a target client, or choose advisory")
    if mode=="advisory":
        clients = []
    if old["installed"]:
        if old["drift"] or (old["profile"],old["mode"],old["clients"]) != (kind,mode,clients):
            raise ValueError("installation drift or policy change, inspect doctor and uninstall first")
        if sha==old["sha256"]:
            return dict(changed=[],dry_run=dry,**old)
        raise ValueError("version changed, uninstall the existing local install before upgrading")
    if local(root,".zerotoken").exists() and any((root/".zerotoken").iterdir()):
        raise ValueError("existing unmanaged .zerotoken directory")
    changes = {}
    managed = {}
    md = ["AGENTS.md"]
    if (root/"AGENTS.override.md").exists():
        md.append("AGENTS.override.md")
    if "claude" in clients or (root/"CLAUDE.md").exists():
        cp = local(root,"CLAUDE.md")
        if not cp.exists() or "@AGENTS.md" not in cp.read_text():
            md.append("CLAUDE.md")
    for name in md + [CLIENTS[k] for k in clients]:
        p = local(root,name)
        before = p.read_bytes() if p.exists() else None
        raw = before or b""
        if name in md:
            if BLOCK.encode() in raw:
                continue
            if b"<!-- zerotoken:" in raw:
                raise ValueError("existing managed instructions conflict")
            heading = b"## Token efficiency\n"
            insert = raw.find(heading)+len(heading) if heading in raw else len(raw)
            after = raw[:insert] + b"\n"+BLOCK.encode()+b"\n" + raw[insert:]
        else:
            client = next(k for k,v in CLIENTS.items() if v==name)
            if client=="codex":
                toml = local(root,".codex/config.toml")
                if toml.exists() and "hooks" in toml.read_text():
                    raise ValueError("check existing inline hooks first")
            after = merge(raw,client)
            if raw and json.loads(raw)==json.loads(after):
                continue
        managed[name] = before is not None
        changes[name] = before,after
    state = dict(version=__version__,profile=kind,mode=mode,clients=clients,
                 managed=managed,sha256=sha)
    changes[APP] = None,blob
    changes[".zerotoken/.gitignore"] = None,b"*\n"
    changes[STATE] = None,(json.dumps(state,indent=2)+"\n").encode()
    if not dry:
        edit(root,changes)
    return dict(changed=list(changes),dry_run=dry,launcher=LAUNCH,
                live_enforcement="unverified",**state)


def uninstall(root):
    old = inspect_install(root)
    if not old["installed"]:
        return {"changed":[]}
    if old["drift"]:
        raise ValueError("managed content changed, inspect doctor before removal")
    changes = {}
    for name,existed in old["managed"].items():
        if name not in ("AGENTS.md","CLAUDE.md","AGENTS.override.md",*CLIENTS.values()):
            raise ValueError("unknown managed path")
        raw = local(root,name).read_bytes()
        if name.endswith(".md"):
            out = raw.replace(b"\n"+BLOCK.encode()+b"\n",b"",1)
            if out==raw:
                raise ValueError("managed Markdown changed")
        else:
            client = next(k for k,v in CLIENTS.items() if v==name)
            out = merge(raw,client,remove=True)
            if json.loads(out)=={} and not existed:
                out = b""
        changes[name] = raw,out if existed or out else None
    for name in (APP, STATE, ".zerotoken/.gitignore"):
        raw = local(root,name).read_bytes()
        if name.endswith(".gitignore") and raw!=b"*\n":
            raise ValueError("changed local ignore file")
        changes[name] = raw,None
    edit(root,changes)
    folder = root/".zerotoken"
    if not any(folder.iterdir()):
        folder.rmdir()
    return dict(changed=list(changes),cache_retained=True)
