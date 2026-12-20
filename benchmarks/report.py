"""Generate Markdown from raw JSON. Each row is an observed measurement."""
import json
from pathlib import Path
from statistics import median
import sys


def total(rows, key, with_commands=True):
    if key in ("wall_ms","cpu_ms"):
        return sum(x[key] for x in rows)
    return sum(x["output"][key]+x["stderr"][key]+(x["command_cost"][key] if with_commands else 0)
               for x in rows)


def subset(run, phases):
    return [r for r in run["rows"] if r["phase"] in phases.split()]


def cost(run, key, method, step, ready=False, with_commands=True):
    r = [x for x in run["rows"] if x["method"]==method and 0<x["step"]<=step]
    extra=0
    if method=="zt":
        if not ready:
            r+=subset(run,"setup doctor brief")
            extra=run["instruction"].get(key,0)
        if step==13:
            r+=subset(run,"unchanged_sync one_edit_sync")
    return total(r,key,with_commands)+extra


def render(data, key):
    runs=data["runs"]
    pub=[r for r in runs if r["project"] not in ("logs","1000","10000")]
    trials=sorted(set(r["trial"] for r in pub))
    names=sorted(set(r["project"] for r in pub))
    assert len(trials)==data["trials"] and len(pub)==4*len(trials)
    for r in pub:
        for method in ("shell","zt"):
            assert sorted(x["step"] for x in r["rows"] if x["method"]==method and x["step"])==list(range(1,14))

    def group(name):
        return [r for r in runs if r["project"]==name]

    def pooled(f):
        return [sum(f(r) for r in pub if r["trial"]==i) for i in trials]

    def m(f):
        return median(pooled(f))

    def metric(rs,ph,k,mode=None,commands=True):
        return median(total([x for x in subset(r,ph) if not mode or x["method"]==mode],k,commands) for r in rs)

    def number(x):
        return f"{x:,.1f}" if isinstance(x,float) else f"{x:,}"

    def row(*values):
        print("| "+" | ".join(str(x) if isinstance(x,str) else number(x) for x in values)+" |")

    def header(*labels):
        print()
        row(*labels)
        row(*(["---"]*len(labels)))

    print("# ZeroToken benchmark results · "+key)
    print()
    print(f"Artifact SHA-256 `{data['artifact']}`. {len(trials)} independent trials per corpus. "
          f"Python {data['python']}, SQLite {data['sqlite']}, tiktoken {data['tiktoken']}, "
          f"{data['git']}, {data['rg']}, {data['os']}.")
    print()
    print("Medians across trials. Totals across public corpora sum the four projects within each trial first. "
          "Tokens count command text and captured output separately. Startup also charges the added instruction once. "
          "These are local text counts, not billed tokens. [Method and caveats](../README.md).")
    print("\n## Cumulative CLI workload across four projects")
    header("Tasks per project","Shell tokens","ZT tokens with startup","ZT tokens excluding startup",
           "Shell ms","ZT ms with startup","ZT child CPU ms")
    for step in (0,1,3,6,9,12,13):
        row(step,*[m(lambda r:cost(r,k,method,step,ready)) for k,method,ready in
                   [(key,"shell",False),(key,"zt",False),(key,"zt",True),
                    ("wall_ms","shell",False),("wall_ms","zt",False),("cpu_ms","zt",False)]])
    print("\nStep 0 includes setup, doctor, brief and the managed instruction. "
          "Steps 1–12 cycle through path, literal and section queries. "
          "Step 13 adds an explicit no-change sync, one edit sync and the same new-line check on both sides.")
    print("\n## Per-project cost through step 13")
    header("Corpus","Shell tokens","ZT tokens","Shell ms","ZT ms","ZT ms min–max")
    for name in names:
        rs=group(name)
        times=[cost(r,"wall_ms","zt",13) for r in rs]
        row(name,median(cost(r,key,"shell",13) for r in rs),median(cost(r,key,"zt",13) for r in rs),
            median(cost(r,"wall_ms","shell",13) for r in rs),median(times),f"{min(times):.1f}–{max(times):.1f}")
    print("\n## Initial index and refresh cost by corpus")
    header("Corpus","Paths","Sections","Cache bytes","Cold setup ms","Index inside setup ms",
           "Cold brief alone ms","No-op sync ms","One-edit sync ms","Rehash ms")
    for name in names+["1000","10000"]:
        rs=group(name)
        if not rs:
            continue
        row(name,rs[0]["counts"]["files"],rs[0]["counts"]["docs"],median(r["db_bytes"] for r in rs),
            metric(rs,"setup","wall_ms"),median(r["initial_sync_ms"] for r in rs),
            metric(rs,"standalone_cold","wall_ms") if name in names else "—",
            metric(rs,"unchanged_sync","wall_ms"),metric(rs,"one_edit_sync","wall_ms"),
            metric(rs,"rehash","wall_ms") if name in names else "—")
    print("\nThe cold brief uses another fresh cache. Initial index time is a subset of setup. "
          "The last two rows, when present, use generated files and fixture hook configuration.")
    print("\n## Component costs on public projects")
    header("Component","Shell tokens","ZT tokens","Shell output tokens","ZT output tokens","Shell ms","ZT ms")
    for phase in ["setup","doctor","brief","filename","literal","section","unchanged_sync","one_edit_sync","post_edit"]:
        def component(k,method,cmd=True):
            return m(lambda r: total([x for x in subset(r,phase) if x["method"]==method],k,cmd))
        row(phase,component(key,"shell"),component(key,"zt"),component(key,"shell",False),
            component(key,"zt",False),component("wall_ms","shell"),component("wall_ms","zt"))
    print("\nThe instruction adds",m(lambda r:r["instruction"][key]),"tokens separately across the four projects.")
    print("\n## Four section requests versus a single full-file read")
    header("Project","Whole file once","Four awk calls","Four ZT section calls","Four ZT calls + startup")
    for name in names:
        rs=group(name)
        row(name,metric(rs,"full_file",key),metric(rs,"section",key,"shell"),metric(rs,"section",key,"zt"),
            median(cost(r,key,"zt",0)+total([x for x in subset(r,"section") if x["method"]=="zt"],key) for r in rs))
    print("\nEach section answer matched the independent raw byte span. A whole-file read includes unrelated "
          "material and is counted once per file. No assumption is made that agents normally do this.")
    print("\n## Synthetic output and hook fixtures")
    header("Operation","Tokens","Wall ms")
    rs=group("logs")
    for phase,method in [("log_full","raw"),("log_tail","shell"),("log_run","zt"),
                         ("log_lookup","shell"),("log_lookup","zt")]:
        row(phase+" "+method,metric(rs,phase,key,method),metric(rs,phase,"wall_ms",method))
    for scale in ["1000","10000"]:
        rs=group(scale)
        if not rs:
            continue
        for phase in ("warm_query","expired_query","hook_start","hook_allow","hook_deny"):
            row(scale+" "+phase,metric(rs,phase,key),metric(rs,phase,"wall_ms"))
    print("\nAll log paths preserve exit 7. Hook rows count local command text and wire output, "
          "which may never enter the model context. They are separate from advisory CLI totals.")


if __name__=="__main__":
    render(json.loads(Path(sys.argv[1]).read_text()),sys.argv[2] if len(sys.argv)>2 else "o200k_base")
    if len(sys.argv)>3:
        dr=json.loads(Path(sys.argv[3]).read_text())
        ds=dr["runs"]
        assert dr["artifact"]==json.loads(Path(sys.argv[1]).read_text())["artifact"]
        assert all(len(subset(r,"locate read"))==8 for r in ds)
        encoding=sys.argv[2]
        print("\n## Follow-up discovery with unique anchors")
        print("\nNo input filename or section. Both methods must find the correct file and exact paragraph range "
              "of its entire ATX section. Query costs exclude setup for both methods. "
              "The baseline uses ripgrep and awk, ZeroToken uses compact search and section.")
        print("\n| Project | Shell tokens | ZT tokens | Shell ms | ZT ms |\n| --- | ---: | ---: | ---: | ---: |")
        for project in sorted({s["project"] for s in ds})+["all"]:
            numbers=[]
            for unit in (encoding,"wall_ms"):
                for method in ("shell","zt"):
                    samples=[sum(total([x for x in subset(s,"locate read") if x["method"]==method],unit)
                                 for s in ds if s["trial"]==i and project in ("all",s["project"]))
                             for i in sorted({s["trial"] for s in ds})]
                    num=median(samples)
                    numbers.append(f"{num:,.1f}" if unit=="wall_ms" else f"{num:,}")
            print("| "+" | ".join([project,*numbers])+" |")
