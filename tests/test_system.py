import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from zerotoken.index import Index
from zerotoken.setup import APP, BLOCK, CLIENTS, package, setup, uninstall


class System(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "example repo"
        self.root.mkdir()
        self.app = self.base / "index.pyz"
        self.app.write_bytes(package())
        env = patch.dict(os.environ, XDG_CACHE_HOME=str(self.base/"cache"))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DOC_INDEX_DB",None)
        self.write("README.md", "Intro\n# API\nDOC-TEST-04\n## Part\nsrc/manual.py:85\n# End\nDone.\n")
        self.write("src/auth/auth_middleware.py","secret_content = 7")
        self.write("src/manual.py","print(1)")
        self.write("src/AuthGate.ts","// code")

    def write(self, name, data):
        p = self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(data if isinstance(data,bytes) else data.encode())
        return p

    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.root)

    def cli(self,*args,ok=0,data="",installed=False,cwd=None):
        proc = subprocess.run([sys.executable,"-IB",self.root/APP if installed else self.app,*args],
                              cwd=cwd or self.root,text=True,input=data,capture_output=True,timeout=15)
        self.assertEqual(proc.returncode,ok,proc.stdout+proc.stderr)
        return json.loads(proc.stdout)

    def index(self):
        i=Index(self.root)
        self.addCleanup(i.db.close)
        return i

    def test_artifact(self):
        self.assertEqual(package(),self.app.read_bytes())
        self.cli("setup","--mode","advisory","--expect-sha256","bad",ok=2)
        self.assertFalse((self.root/APP).exists())

    def test_non_git(self):
        self.write(".gitignore","hidden/\n")
        self.write("hidden/test.txt","forbidden")
        self.assertEqual(1,self.cli("brief")["counts"]["doc_files"])

    def test_git_discovery(self):
        self.git("init","-q")
        self.write("forced.txt","keep")
        self.git("add","forced.txt")
        self.write(".gitignore","*.txt\n")
        self.write("ignored.txt","ignore")
        self.assertEqual(2,self.cli("sync")["docs_indexed"])
        self.assertEqual(1,len(self.cli("files","--ext",".txt")["matches"]))

    def test_ignore_and_symlinks(self):
        for name in (".env.local","config/secret.txt","id_rsa.pem","node_modules/demo.md",
                     ".gitignore.key","log/db.sqlite","credentials/foo.txt","dist/x.py"):
            self.write(name,"forbidden")
        (self.root/"link.md").symlink_to(self.app)
        (self.root/"outside").symlink_to(self.base)
        self.assertEqual(4,self.cli("brief")["counts"]["files"])
        for name in ("../index.pyz","link.md",".env.local","/etc/passwd"):
            self.cli("toc",name,ok=2)

    def test_paths(self):
        self.assertEqual(self.cli("files","auth middleware")["matches"][0]["path"],"src/auth/auth_middleware.py")
        self.assertEqual(1,len(self.cli("files","gate")["matches"]))
        self.assertEqual(1,len(self.cli("files","manual.py:85")["matches"]))
        self.assertEqual([],self.cli("search","secret_content")["matches"])
        self.assertEqual(3,self.cli("tree","--depth","1")["entries"][1]["file_count"])

    def test_incremental(self):
        i=self.index()
        self.assertEqual(1,i.sync()["docs_indexed"])
        self.assertEqual(0,i.sync()["docs_indexed"])
        self.assertTrue(i.sync(auto=True)["cooldown"])
        self.write("README.md","# Changed\n")
        self.assertEqual(1,i.sync()["docs_indexed"])
        self.assertEqual([],i.search("DOC-TEST-04")["matches"])
        (self.root/"README.md").unlink()
        self.assertEqual(1,i.sync()["docs_removed"])
        self.assertFalse(i.search("Changed")["matches"])
        self.assertFalse(i.files("README")["matches"])

    def test_parallel(self):
        with ThreadPoolExecutor(max_workers=5) as pool:
            result=list(pool.map(lambda n:self.cli("brief")["counts"]["doc_files"],range(5)))
        self.assertEqual([1]*5,result)

    def test_binary_and_config(self):
        i=self.index()
        i.sync()
        self.write("README.md",b"\x00binary")
        i.sync()
        self.assertEqual([],i.search("API")["matches"])
        self.write(".docindex.json",'{"max_bytes":4}')
        self.write("README.md","test oversized")
        self.assertEqual(0,self.cli("sync")["docs_indexed"])

    def test_fence_and_paging(self):
        b=("---\ntitle: X\n---\n# Top ###\n   ~~~~\n# hidden\n   ~~~~\n"
           "````py\n```\n## example\n````\n## Child\n🤖\n# Next").replace("\n","\r\n")
        self.write("README.md",b)
        i=self.index()
        i.sync()
        self.assertEqual(["(preamble)","Top","Child","Next"],[s["heading"] for s in i.toc("README.md")["sections"]])
        parts=[]
        offset=0
        while offset is not None:
            data=i.section("README.md","Top",offset,7,True)
            parts.append(data["content"])
            offset=data["next_offset"]
        self.assertEqual(b[b.index("# Top"):b.index("# Next")],"".join(parts))

    def test_ambiguity(self):
        self.write("a.md","# Same\n# Same")
        self.write("b.txt","no heading")
        self.cli("section","a.md","Same",ok=2)
        self.assertEqual("(root)",self.cli("section","b.txt","0")["heading"])

    def test_fts(self):
        self.write("b.md","DOC TEST 04\nAPI-01.02")
        i=self.index()
        i.sync()
        for term in ("API-01.02","TEST","src/manual.py:85","manual.py","Done.","part*",'foo -bar "unclosed (a:b) *'):
            self.assertIn("matches",i.search(term))
        self.assertEqual(2,len(i.search("DOC-TEST-04")["matches"]))
        result=i.search("DOC-TEST-04",literal=True,around=1)["matches"]
        self.assertEqual([3],[r["match_line"] for r in result])
        for bad in ["***","(((","\x00"]:
            with self.assertRaises(ValueError):
                i.search(bad)

    def test_stale(self):
        i=self.index()
        i.sync()
        sha=i.document("README.md")
        p=self.root/"README.md"
        st=p.stat()
        p.write_bytes(p.read_bytes().replace(b"Done",b"Live"))
        os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
        with self.assertRaises(ValueError):
            i.document("README.md",sha)
        self.assertEqual(1,i.sync(verify=True)["docs_indexed"])

    def test_readonly_and_mismatch(self):
        i=self.index()
        i.sync()
        self.assertTrue(self.cli("--read-only","brief")["snapshot"])
        self.cli("--read-only","sync",ok=2)
        self.cli("--root",str(self.base),"--db",str(i.path),"brief",ok=2)
        other=self.base/"other"
        other.mkdir()
        self.cli("--root",str(other),"--db",str(i.path),"brief",ok=2)

    def test_foreign_db(self):
        db=self.base/"other.sqlite"
        c=sqlite3.connect(db)
        c.execute("CREATE TABLE unrelated(a)")
        c.close()
        self.cli("--db",str(db),"brief",ok=2)

    def test_archive(self):
        self.write(".docindex.json",'{"archive_max_entries":2,"archive_max_bytes":30000}')
        result=self.cli("archive-put","a",data="log\n"*6000+"password=PRIVATE\nmarker")
        self.assertFalse(result["truncated"])
        read=self.cli("archive-read","1","--offset","24000")
        self.assertNotIn("PRIVATE",read["content"])
        self.cli("archive-put","b",data="again\n"*2000)
        self.assertFalse(self.cli("archive-search","marker")["matches"])
        self.cli("archive-put","c",data="test")
        self.cli("archive-put","d",data="test")
        self.assertFalse(self.cli("archive-search","again")["matches"])
        self.cli("sync","--full")
        self.assertEqual(2,len(self.cli("archive-search","test")["matches"]))

    def test_exit(self):
        result=self.cli("run","failure","--",sys.executable,"-c","print('oops');exit(7)",ok=7)
        self.assertIn("oops",result["tail"])
        self.assertEqual(result["exit_code"],7)
        result=self.cli("--read-only","run","failure","--",sys.executable,"-c","exit(7)",ok=7)
        self.assertIn("archive_error",result)

    def test_install(self):
        self.git("init","-q")
        self.write("AGENTS.md","Keep this")
        existing={"hooks":{"Stop":[{"hooks":[{"type":"command","command":"example"}]}]}}
        self.write(".codex/hooks.json",json.dumps(existing))
        self.cli("setup","--agents","codex","--dry-run")
        self.assertFalse((self.root/APP).exists())
        self.cli("setup","--agents","codex")
        self.assertEqual([],self.cli("setup","--agents","codex")["changed"])
        self.cli("doctor","--check",installed=True,cwd=self.root/"src")
        self.cli("uninstall",installed=True)
        self.assertEqual("Keep this",(self.root/"AGENTS.md").read_text())
        self.assertEqual(existing,json.loads((self.root/".codex/hooks.json").read_bytes()))
        self.assertFalse((self.root/APP).exists())

    def test_malformed_install(self):
        self.git("init","-q")
        self.write(".codex/hooks.json","{")
        self.cli("setup","--agents","codex",ok=2)
        self.assertFalse((self.root/"AGENTS.md").exists())

    def test_restricted_profile(self):
        self.git("init","-q")
        self.write(".zerotoken-restricted","")
        self.write(".codex/hooks.json","{}")
        self.git("add",".")
        self.write("untracked.md","DONTINDEX")
        self.cli("setup","--mode","enforce",ok=2)
        self.assertEqual("advisory",self.cli("setup")["mode"])
        self.assertEqual("{}",(self.root/".codex/hooks.json").read_text())
        self.assertFalse(self.cli("files","untracked")["matches"])

    def test_hooks(self):
        self.git("init","-q")
        self.write("long.md","X"*17000)
        self.cli("setup","--agents",",".join(CLIENTS))
        for client in CLIENTS:
            anti=client=="antigravity"
            def event(action,command):
                payload={"hookEventName":action,"toolCall":{"name":"run_command","args":{"command":command}}} if anti else {
                    "hook_event_name":action,"tool_name":"Bash","tool_input":{"command":command}}
                return self.cli("hook",client,data=json.dumps(payload),installed=True)
            self.assertIn("ZeroToken",str(event("SessionStart","")))
            for cmd in ("rg --files","cat long.md","find . -type f","git ls-files"):
                self.assertIn("deny",str(event("PreToolUse",cmd)))
            for cmd in ("git status","git diff","cat AGENTS.md","python3 -m unittest","rg foo src","cat src/manual.py"):
                self.assertEqual({},event("PreToolUse",cmd))
        self.cli("uninstall")

    def test_exact_line_coverage(self):
        self.write("D.md","# Section\nDOC-04\nDOC-04 again\n")
        result=self.cli("search","DOC-04","--compact")
        self.assertEqual([2,3],[r["line"] for r in result["matches"]])

    def test_policy_drift(self):
        self.git("init","-q")
        self.cli("setup","--agents","codex")
        self.write(".codex/hooks.json","{}")
        self.cli("doctor","--check",ok=1)
        self.cli("uninstall",ok=2)

    def test_config_exclusion(self):
        self.cli("sync")
        self.write(".docindex.json",'{"exclude":["README.md"]}')
        self.cli("--no-sync","search","API",ok=2)
        self.assertFalse(self.cli("search","API")["matches"])

    def test_existing_change_survives(self):
        self.cli("setup","--mode","advisory")
        p=self.root/"AGENTS.md"
        with p.open("a") as f:
            f.write("New instructions")
        self.cli("uninstall")
        self.assertEqual(p.read_text(),"New instructions")

    def test_failed_inventory_keeps_previous_snapshot(self):
        i=self.index()
        i.sync()
        with patch("zerotoken.index.inventory", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                i.sync(full=True)
        self.assertTrue(i.search("API")["matches"])

    def test_cli_mcp_parity(self):
        try:
            from mcp.server.fastmcp import FastMCP
        except ImportError:
            self.skipTest("optional mcp package absent")
        import asyncio
        from zerotoken.mcp_server import server
        app=server(self.root)
        async def sample():
            tools=await app.list_tools()
            self.assertEqual(11,len(tools))
            self.assertFalse({"run","setup","uninstall"} & {t.name for t in tools})
            result=await app.call_tool("files",{"query":"manual.py"})
            self.assertEqual(self.cli("files","manual.py"),json.loads(result[0].text))
        asyncio.run(sample())

    def test_existing_lifecycle_policy(self):
        self.git("init", "-q")
        hooks = '{"hooks":{"UserPromptSubmit":[],"Stop":[]}}'
        p = self.write(".codex/hooks.json", hooks)
        self.git("add", ".")
        self.cli("setup", "--agents", "codex", "--mode", "enforce", ok=2)
        result = self.cli("setup")
        self.assertEqual(result["profile"], "restricted")
        self.assertEqual(result["mode"], "advisory")
        self.assertEqual(p.read_text(), hooks)
