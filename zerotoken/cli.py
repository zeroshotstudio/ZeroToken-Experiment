"""CLI and machine-readable health checks."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from . import __version__, archive
from .index import Index, FTS
from .repository import discover,digest,git
from .setup import CLIENTS, atomic, inspect_install, package, setup, uninstall


def parser():
    p = argparse.ArgumentParser(prog="zerotoken")
    p.add_argument("--version",action="version",version=__version__)
    p.add_argument("--root")
    p.add_argument("--db")
    p.add_argument("--read-only",action="store_true")
    p.add_argument("--no-sync",action="store_true")
    commands=p.add_subparsers(dest="cmd",required=True)
    for name in ("brief","uninstall","mcp"):
        commands.add_parser(name)
    commands.add_parser("hook").add_argument("client",choices=CLIENTS)
    commands.add_parser("build").add_argument("output")
    s=commands.add_parser("setup")
    s.add_argument("--mode",choices=("auto","enforce","advisory","warn"),default="auto")
    s.add_argument("--agents",default="auto")
    s.add_argument("--profile",choices=("auto","generic","restricted"),default="auto")
    s.add_argument("--dry-run",action="store_true")
    s.add_argument("--expect-sha256")
    s=commands.add_parser("doctor")
    s.add_argument("--json",action="store_true")
    s.add_argument("--check",action="store_true")
    s=commands.add_parser("sync")
    s.add_argument("--full",action="store_true")
    s.add_argument("--verify",action="store_true")
    s=commands.add_parser("verify")
    s.add_argument("path")
    s.add_argument("--sha256",required=True)
    for cmd,cap in (("files",25),("search",8),("archive-search",5),("tree",100),
                    ("recent",5),("toc",100),("archive-read",4000)):
        s=commands.add_parser(cmd)
        s.add_argument("--limit",type=int,default=cap)
        if cmd=="tree":
            s.add_argument("prefix",nargs="?",default="")
            s.add_argument("--depth",type=int,default=2)
        elif cmd in ("recent","toc","archive-read"):
            s.add_argument("path")
            s.add_argument("--offset",type=int,default=0)
            s.add_argument("--max-level",type=int,default=3)
        else:
            if cmd=="files":
                s.add_argument("q",nargs="?",default="")
                s.add_argument("--ext",default="")
            else:
                s.add_argument("q")
            s.add_argument("--glob","--path-glob",default="*")
            if cmd=="search":
                s.add_argument("--literal",action="store_true")
                s.add_argument("--around",type=int)
                s.add_argument("--compact",action="store_true")
    s=commands.add_parser("section")
    s.add_argument("path")
    s.add_argument("selector")
    s.add_argument("--include-children",action="store_true")
    s.add_argument("--offset",type=int,default=0)
    s.add_argument("--max-chars",type=int,default=12000)
    s.add_argument("--sha256")
    commands.add_parser("archive-put").add_argument("ref")
    s=commands.add_parser("run")
    s.add_argument("ref")
    s.add_argument("argv",nargs=argparse.REMAINDER)
    return p


def check(index):
    with index.db as db:
        integrity=db.execute("PRAGMA quick_check").fetchone()[0]
        if integrity!="ok" or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("database integrity failed")
        if not index.ro:
            for t in FTS:
                db.execute(f"INSERT INTO {t}_fts({t}_fts,rank) VALUES('integrity-check',1)")
    state=inspect_install(index.root)
    checklist = {
        "sqlite":"PASS",
        "fts_integrity":"PENDING" if index.ro else "PASS",
        "managed_files":("PASS" if not state["drift"] else "FAIL") if state["installed"] else "PENDING",
        "runtime_hook_verification":"PENDING" if state.get("clients") else "N/A",
        "measured_token_savings":"PENDING",
    }
    return dict(checklist=checklist,python=sys.version.split()[0],sqlite=sqlite3.sqlite_version,
                db=str(index.path),journal=db.execute("PRAGMA journal_mode").fetchone()[0],
                disk_bytes=sum(p.stat().st_size for p in index.path.parent.glob(index.path.name+"*")),
                integrity=integrity,fts_checked=not index.ro,installation=state,**index.brief())


def dispatch(i,a):
    c=a.cmd
    if hasattr(a,"limit"):
        if not 1<=a.limit<=(32000 if c=="archive-read" else 100):
            raise ValueError("limit out of range")
    if getattr(a,"offset",0)<0:
        raise ValueError("negative offset")
    if c=="sync":
        return i.sync(a.full,a.verify)
    if c=="archive-put":
        return archive.put(i,a.ref,archive.capture(sys.stdin.buffer,i.c["archive_max_bytes"]))
    if c=="archive-read":
        return archive.read(i,int(a.path),a.offset,a.limit)
    if c=="archive-search":
        return archive.search(i,a.q,a.limit)
    i.ready(a.no_sync)
    if c=="doctor":
        return check(i)
    if c=="brief":
        data=i.brief()
        if (i.root/".git").exists():
            try:
                data["head"]=git(i.root,"rev-parse","--short","HEAD").decode().strip()
                data["branch"]=git(i.root,"branch","--show-current").decode().strip()
            except subprocess.CalledProcessError:
                data["head"]=None
        return data
    if c=="files":
        return i.files(a.q,a.glob,a.ext,a.limit)
    if c=="search":
        if not a.compact:
            return i.search(a.q,a.glob,a.limit,a.literal,a.around)
        return i.compact(a.q,a.glob,a.limit,a.around or 0)
    if c=="tree":
        return i.tree(a.prefix,a.depth,a.limit)
    if c=="verify":
        if not a.sha256:
            raise ValueError("hash required")
        return {"verified":i.document(a.path,a.sha256)}
    if c=="section":
        return i.section(a.path,a.selector,a.offset,a.max_chars,a.include_children,a.sha256)
    if c in ("recent","toc"):
        return i.toc(a.path,a.max_level,a.limit,a.offset,c=="recent")
    raise ValueError("unsupported operation")


def execute(a):
    root=discover(a.root)
    if a.cmd=="build":
        blob=package()
        out=Path(a.output)
        if out.exists() and out.read_bytes()!=blob:
            raise ValueError("use a new artifact filename")
        atomic(out,blob)
        return {"path":str(out),"sha256":digest(blob)},0
    if a.cmd=="setup":
        if a.db or a.read_only or os.getenv("DOC_INDEX_DB"):
            raise ValueError("setup requires the standard writable per-worktree cache")
        # Reject unusable caches and invalid settings before editing project files.
        if not a.dry_run:
            probe=Index(root)
            probe.db.close()
        out=setup(root,a.profile,a.mode,a.agents,a.dry_run,a.expect_sha256)
        if not a.dry_run:
            try:
                i=Index(root)
                try:
                    out["sync"]=i.sync(verify=True)
                    out["checks"]=check(i)
                finally:
                    i.db.close()
            except Exception:
                if out["changed"]:
                    uninstall(root)
                raise
        return out,0
    if a.cmd=="uninstall":
        return uninstall(root),0
    if a.cmd=="hook":
        from .hooks import handle
        return handle(root,a.client,json.loads(sys.stdin.buffer.read(2**20))),0
    if a.cmd=="mcp":
        from .mcp_server import serve
        serve(root,a.db,a.read_only)
        return None,0
    i=Index(root,a.db,a.read_only)
    try:
        if a.cmd=="run":
            return archive.run(i,a.ref,a.argv)
        result=dispatch(i,a)
        if a.cmd=="doctor" and a.check:
            s=result["installation"]
            if not s["installed"] or s["drift"] or not result["fts_checked"]:
                return result,1
        if a.no_sync or i.ro:
            result["snapshot"]=True
        return result,0
    finally:
        i.db.close()


def main():
    a=parser().parse_args()
    try:
        out,code=execute(a)
    except Exception as exc:
        if a.cmd=="hook":
            out,code={},0
            print("ZeroToken hook unavailable",file=sys.stderr)
        else:
            out,code={"error":type(exc).__name__,"detail":str(exc)[:360]},2
    if out is not None:
        print(json.dumps(out,ensure_ascii=False,separators=(",",":")))
    raise SystemExit(code)
