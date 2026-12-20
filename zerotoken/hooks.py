"""Conservative policy for known tool shapes. Unknown operations retain client policy."""
import json
import shlex
import sqlite3
from pathlib import Path

from .index import Index, cache
from .repository import is_restricted, local
from .setup import LAUNCH, STATE


def classify(root, event, threshold):
    call = event.get("toolCall",{})
    name = call.get("name",event.get("tool_name",""))
    args = call.get("args", event.get("tool_input",{}))
    cwd = Path(event.get("cwd") or root).resolve()
    target = None
    if name in ("Bash","run_command","exec_command"):
        cmd = args.get("command",args.get("CommandLine",""))
        if any(c in cmd for c in "|;&<>\n"):
            return
        parts = shlex.split(cmd)
        if not parts:
            return
        exe = Path(parts[0]).name
        rest = parts[1:]
        broad = ((exe=="find" and rest in ([],["."],[".","-type","f"])) or
                 (exe=="ls" and any(v.startswith("-") and "R" in v for v in rest)) or
                 (exe=="tree" and rest in ([],["."])) or
                 (exe=="rg" and rest in (["--files"],["--files","."])) or
                 (exe=="git" and rest==["ls-files"]))
        if broad and cwd==root:
            return "tree"
        if exe=="cat" and len(rest)==1:
            target = rest[0]
    elif name in ("Glob","glob","find_by_name") and args.get("pattern") in ("**/*","**"):
        if args.get("path","") in ("",".",str(root)) and cwd==root:
            return "tree"
    elif name in ("Read","read_file") or name.endswith(("__read_file","__read_text_file")):
        if any(k in args for k in ("offset","limit","start_line","end_line","head","tail")):
            return
        target = args.get("file_path") or args.get("path") or args.get("file")
    if target:
        path = (cwd/target).resolve()
        if path.name in ("AGENTS.md","CLAUDE.md","AGENTS.override.md","SKILL.md"):
            return
        if path.is_relative_to(root) and path.is_file() and path.stat().st_size>threshold:
            return "toc "+shlex.quote(path.relative_to(root).as_posix())


def handle(root, client, event):
    anti = client=="antigravity"
    action = event.get("hookEventName" if anti else "hook_event_name")
    state = json.loads(local(root,STATE).read_bytes())
    if is_restricted(root) or client not in state["clients"] or state["mode"] not in ("enforce","warn"):
        return {}
    if action not in ("PreToolUse","SessionStart"):
        return {}
    if action=="PreToolUse":
        from .repository import settings
        advice = classify(root,event,settings(root)["threshold"])
        if not advice:
            return {}
    try:
        index = Index(root,cache(root)/"index.sqlite",readonly=True)
        try:
            index.ready(True)
            if action=="SessionStart":
                info = index.brief()
                message = f"ZeroToken {LAUNCH} | cached counts {info['counts']}. Use files, search and section."
                if anti:
                    return {"injectSteps":[{"systemMessage":{"systemMessage":message}}]}
                return {"hookSpecificOutput":{"hookEventName":action,"additionalContext":message}}
            if advice.startswith("toc "):
                index.document(shlex.split(advice)[1])
        finally:
            index.db.close()
    except (OSError,ValueError,sqlite3.Error):
        msg = "ZeroToken unavailable. Use scoped reads and run "+LAUNCH+" sync"
        if anti:
            return {"injectSteps":[{"systemMessage":{"systemMessage":msg}}]} if action=="SessionStart" else {}
        return {"systemMessage":msg}
    why = "Use this bounded lookup from the project root: "+LAUNCH+" "+advice
    if state["mode"]=="warn":
        return {"reason":why} if anti else {"systemMessage":why}
    if anti:
        return {"decision":"deny","reason":why}
    return {"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny",
                                  "permissionDecisionReason":why}}
