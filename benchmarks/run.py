"""Measure the unmodified ZeroToken 0.1.1 CLI. No model calls or repository uploads."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import resource
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import time

import tiktoken

from corpus import SOURCES, prepare

ARTIFACT = "4e931054d518a0c678534febb18eb2d1c6e58d381bf1fd1767c2a6575405fe64"
ENC = {key: tiktoken.get_encoding(key) for key in ("o200k_base", "cl100k_base")}
CASES = {
    "httpx": ("CHANGELOG.md", ["_client.py","_config.py","_models.py","_auth.py"]),
    "mkdocs": ("README.md", ["defaults.py","config_options.py","gh_deploy.py","files.py"]),
    "pip": ("docs/html/topics/dependency-resolution.md",
            ["req_install.py","resolution.py","req_uninstall.py","install.py"]),
    "pydantic": ("HISTORY.md", ["main.py","_core_utils.py","_generate_schema.py","_fields.py"]),
}
SECTIONS = [0,1,2,3]
TOOL = ["python3","-I",".zerotoken/zerotoken.pyz"]


def require(test, error):
    if not test:
        raise RuntimeError(error)


def length(text):
    return {"bytes":len(text.encode()), **{key:len(enc.encode_ordinary(text)) for key,enc in ENC.items()}}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def cpu():
    usage=resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_stime+usage.ru_utime


class Trial:
    def __init__(self, base, project, number, src, artifact):
        self.home=base
        self.root=base/"project"
        self.project=project
        self.number=number
        self.artifact=artifact
        self.rows=[]
        self.environment={k:v for k,v in os.environ.items()
                          if not k.startswith(("GIT_", "DOC_INDEX_", "ZEROTOKEN_", "RIPGREP_", "PYTHON"))}
        self.environment.update(XDG_CACHE_HOME=str(base/"cache"),GIT_CONFIG_GLOBAL=os.devnull,
                                GIT_CONFIG_NOSYSTEM="1",LC_ALL="C.UTF-8")
        if src:
            shutil.copytree(src,self.root)
        else:
            self.root.mkdir()
        shutil.copyfile(artifact,base/"zt.pyz")

    def git(self,*args):
        return subprocess.check_output(["git",*args],cwd=self.root,env=self.environment)

    def init(self):
        self.git("init","-q")
        self.git("add","--force",".")
        self.git("-c","user.name=Benchmark","-c","user.email=example@example.invalid",
                 "commit","-qm","fixture")
        self.tree=self.git("write-tree").decode().strip()

    def invoke(self, phase, method, argv, step=0, stdin=None, status=0):
        before=cpu()
        start=time.perf_counter_ns()
        proc=subprocess.run(argv,cwd=self.root,env=self.environment,capture_output=True,
                            input=stdin,timeout=90)
        elapsed=(time.perf_counter_ns()-start)/1e6
        used=(cpu()-before)*1000
        if proc.returncode!=status:
            raise RuntimeError(f"{self.project}/{phase}/{method} {argv}: {proc.returncode} {proc.stderr[:300]} {proc.stdout[:180]}")
        out=proc.stdout.decode()
        metric=dict(phase=phase,method=method,step=step,wall_ms=round(elapsed,3),
                    cpu_ms=round(used,3),status=proc.returncode,command=shlex.join(argv),
                    command_cost=length(shlex.join(argv)),output=length(out),
                    stderr=length(proc.stderr.decode()),output_sha256=sha(proc.stdout))
        self.rows.append(metric)
        return out

    def setup(self, hooks=False):
        args=["--agents","codex","--mode","enforce"] if hooks else ["--mode","advisory"]
        data=json.loads(self.invoke("setup","zt",["python3","-I","../zt.pyz","setup",*args]))
        self.counts=data["checks"]["counts"]
        self.sync_ms=data["sync"]["elapsed_ms"]
        self.instruction=length((self.root/"AGENTS.md").read_text())
        self.db_bytes=sum(p.stat().st_size for p in (self.home/"cache").rglob("*") if p.is_file())
        require(data["sha256"]==sha(self.artifact.read_bytes()),"wrong artifact")
        require(data["checks"]["fts_checked"],"integrity skipped")

    def pair(self, phase, step, shell, zt):
        args=[("shell",shell),("zt",TOOL+zt)]
        if (self.number+step)%2:
            args.reverse()
        collected={k:self.invoke(phase,k,cmd,step) for k,cmd in args}
        return collected["shell"],json.loads(collected["zt"])

    def tasks(self):
        path, filenames=CASES[self.project]
        raw=(self.root/path).read_text()
        # Choose the first four H2 sections in file order, before seeing timings.
        heads=list(re.finditer(r"^## (.+)$",raw,re.M))
        self.init()
        self.setup()
        self.invoke("brief","zt",TOOL+["brief"])
        self.invoke("doctor","zt",TOOL+["doctor","--check"])
        require(self.invoke("full_file","cat",["cat",path])==raw,"cat mismatch")
        for round_id,idx in enumerate(SECTIONS):
            step=round_id*3
            f=filenames[round_id]
            glob="*/"+f
            expected=sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob(f)
                            if p.is_file() and ".git" not in p.parts)
            base,output=self.pair("filename",step+1,["git","ls-files","--",glob],
                                  ["files","--glob",glob])
            require(expected and sorted(base.splitlines())==expected==
                    sorted(i["path"] for i in output["matches"]) and not output["truncated"],
                    f"{self.project} {f} path mismatch")
            heading=heads[idx].group(1)
            label="## "+heading
            truth=[(i,line) for i,line in enumerate(raw.splitlines(),1) if label in line]
            base,output=self.pair("literal",step+2,["rg","-n","-F",label,path],
                                  ["search",label,"--compact","--glob",path])
            parsed=[(int(l.partition(":")[0]),l.partition(":")[2]) for l in base.splitlines()]
            require(parsed==truth==sorted((m["line"],m["text"]) for m in output["matches"])
                    and not output["truncated"], f"{self.project} {label} literal mismatch")
            target=raw[heads[idx].start():heads[idx+1].start()]
            base,output=self.pair("section",step+3,
                                  ["awk","-v","h="+label,"/^## /{p=($0==h)} p",path],
                                  ["section",path,heading,"--include-children"])
            require(base==target==output["content"] and not output["truncated"]
                    and output["file_sha256"]==sha(raw.encode()),f"{self.project} {label} section mismatch")
        # A forced refresh has the same scan path as an expired cooldown, without sleeps.
        unchanged=json.loads(self.invoke("unchanged_sync","zt",TOOL+["sync"]))
        require(unchanged["docs_indexed"]==0,"warm unexpectedly parsed")
        file=self.root/path
        file.write_text(raw+"\n## Benchmark edit\n\nZT-BENCH-REVISION-1\n")
        changed=json.loads(self.invoke("one_edit_sync","zt",TOOL+["sync"]))
        require(changed["docs_indexed"]==1,"wrong edit count")
        base,output=self.pair("post_edit",13,["rg","-n","-F","ZT-BENCH-REVISION-1",path],
                              ["search","ZT-BENCH-REVISION-1","--compact","--glob",path])
        require(len(output["matches"])==1 and
                f'{output["matches"][0]["line"]}:{output["matches"][0]["text"]}\n'==base,"edit missed")
        verified=json.loads(self.invoke("rehash","zt",TOOL+["sync","--verify"]))
        require(verified["docs_indexed"]==0,"unexpected reparse")
        self.invoke("uninstall","zt",TOOL+["uninstall"])
        file.write_text(raw)
        self.environment["XDG_CACHE_HOME"]=str(self.home/"standalone")
        self.invoke("standalone_cold","zt",["python3","-I","../zt.pyz","brief"])
        require(not self.git("status","--porcelain"),"working copy drift")

    def record(self):
        return dict(project=self.project,trial=self.number,tree=self.tree,counts=self.counts,
                    instruction=self.instruction,db_bytes=self.db_bytes,initial_sync_ms=self.sync_ms,
                    rows=self.rows)

    def extra(self, n):
        for j in range(n):
            folder=self.root/"src"/f"module_{j%100:03}"
            folder.mkdir(parents=True,exist_ok=True)
            if j%50:
                (folder/f"service_{j}.py").write_text(f"VALUE = {j}\n")
            else:
                (folder/f"guide_{j}.md").write_text(f"# Guide {j}\n\n"+("Synthetic example. "*110)+"\n")
        self.init()
        self.setup(hooks=True)
        for name, args in [("SessionStart",{}),("PreToolUse",{"command":"git status"}),
                           ("PreToolUse",{"command":"rg --files"})]:
            payload=json.dumps(dict(hook_event_name=name,tool_name="Bash",tool_input=args)).encode()
            which="start" if name=="SessionStart" else "allow" if args["command"]=="git status" else "deny"
            out=json.loads(self.invoke("hook_"+which,"fixture",TOOL+["hook","codex"],stdin=payload))
            require(("deny" in str(out))==(which=="deny"),"wrong policy result")
            if which=="start":
                require("additionalContext" in out["hookSpecificOutput"],"missing context")
        warm=json.loads(self.invoke("warm_query","zt",TOOL+["files","service_1.py"]))
        require(warm["matches"][0]["path"]=="src/module_001/service_1.py","wrong warm path")
        time.sleep(1.6)
        expired=json.loads(self.invoke("expired_query","zt",TOOL+["files","service_1.py"]))
        require(expired==warm,"expired query mismatch")
        self.invoke("unchanged_sync","zt",TOOL+["sync"])
        (self.root/"src/module_000/guide_0.md").write_text("# Changed\n")
        changed=json.loads(self.invoke("one_edit_sync","zt",TOOL+["sync"]))
        require(changed["docs_indexed"]==1,"synthetic edit missed")
        self.invoke("uninstall","zt",TOOL+["uninstall"])

    def logs(self):
        writer = ('import sys\nfor i in range(5000): print(f"check-{i:04d} passed on fixture-{i%101:03d}")\n'
                  'print("FAIL sample-071 expected=17 actual=19")\nsys.exit(7)\n')
        (self.root/"check.py").write_text(writer)
        self.init()
        self.setup()
        expected="FAIL sample-071 expected=17 actual=19"
        full=self.invoke("log_full","raw",["python3","check.py"],status=7)
        tail=self.invoke("log_tail","shell",["sh","-c",
              'python3 check.py >run.log 2>&1; code=$?; tail -c 640 run.log; exit "$code"'],status=7)
        report=json.loads(self.invoke("log_run","zt",TOOL+["run","demo","--","python3","check.py"],status=7))
        require(report["tail"]==tail==full[-640:] and expected in tail and report["exit_code"]==7,
                "log mismatch")
        base=self.invoke("log_lookup","shell",["rg","-F","sample-071","run.log"])
        hit=json.loads(self.invoke("log_lookup","zt",TOOL+["archive-search","sample-071"]))
        require(expected in base and expected in hit["matches"][0]["snippet"],"wrong log reference")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("artifact",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--trials",type=int,default=5)
    parser.add_argument("--expected-artifact",default=ARTIFACT)
    parser.add_argument("--archives",type=Path,help="Directory containing the four original tar.gz files")
    parser.add_argument("--quick",action="store_true",help="Run just one trial and omit scale cases")
    a=parser.parse_args()
    require(sha(a.artifact.read_bytes())==a.expected_artifact,"unexpected artifact")
    if a.output.exists():
        raise FileExistsError(a.output)
    count=1 if a.quick else a.trials
    require(count>0,"trials must be positive")
    data={"artifact":a.expected_artifact,"python":platform.python_version(),"sqlite":sqlite3.sqlite_version,
          "os":platform.platform(),"git":subprocess.check_output(["git","--version"],text=True).strip(),
          "rg":subprocess.check_output(["rg","--version"],text=True).splitlines()[0],
          "tiktoken":tiktoken.__version__,"encodings":list(ENC),"trials":count,"runs":[]}
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)/"inputs"
        folder.mkdir()
        for name,(url,_) in SOURCES.items():
            if a.archives:
                filename=url.split("/")[-1]
                shutil.copyfile(a.archives/filename,folder/filename)
            prepare(folder,name)
        for k in range(count):
            cases=list(CASES)+["logs"]+([] if a.quick else ["1000","10000"])
            for name in cases[k:]+cases[:k]:
                with tempfile.TemporaryDirectory() as td:
                    t=Trial(Path(td),name,k,folder/name if name in CASES else None,a.artifact)
                    if name in CASES:
                        t.tasks()
                    elif name=="logs":
                        t.logs()
                    else:
                        t.extra(int(name))
                    data["runs"].append(t.record())
                    print("passed",k+1,name,flush=True)
    a.output.write_text(json.dumps(data,indent=2)+"\n")


if __name__=="__main__":
    main()
