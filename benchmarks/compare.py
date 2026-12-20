"""Refuse mismatched experiments. Compare medians of the same four-project workload."""
import json
from pathlib import Path
from statistics import median
import sys
from report import cost,subset


def extract(path):
    d=json.loads(Path(path).read_text())
    pub=[r for r in d["runs"] if r["project"] in ("httpx","mkdocs","pip","pydantic")]
    per_trial={}
    for run in pub:
        row=per_trial.setdefault(run["trial"],{})
        if run["project"] in row:
            raise ValueError("duplicate observation")
        row[run["project"]]=run
    if len(per_trial)<3 or any(len(r)!=4 for r in per_trial.values()):
        raise ValueError("need at least three complete trials")
    def fingerprint(r):
        return r["tree"],sorted((x["phase"],x["method"],x["step"],x["command"]) for x in r["rows"])
    signatures=[{p:fingerprint(r) for p,r in t.items()} for t in per_trial.values()]
    if not all(s==signatures[0] for s in signatures):
        raise ValueError("inconsistent workload")
    def aggregate(func):
        return median(sum(func(r) for r in t.values()) for t in per_trial.values())
    data={"startup_tokens":aggregate(lambda r:cost(r,"o200k_base","zt",0)),
          "usage_tokens":aggregate(lambda r:cost(r,"o200k_base","zt",13,True)),
          "end_to_end_tokens":aggregate(lambda r:cost(r,"o200k_base","zt",13)),
          "targeted_shell_tokens":aggregate(lambda r:cost(r,"o200k_base","shell",13)),
          "end_to_end_ms":aggregate(lambda r:cost(r,"wall_ms","zt",13)),
          "shell_ms":aggregate(lambda r:cost(r,"wall_ms","shell",13)),
          "setup_ms":aggregate(lambda r:subset(r,"setup")[0]["wall_ms"]),
          "cache_bytes":aggregate(lambda r:r["db_bytes"])}
    return d,signatures[0],data


if __name__=="__main__":
    before,a,old=extract(sys.argv[1])
    after,b,new=extract(sys.argv[2])
    if a!=b or before["tiktoken"]!=after["tiktoken"]:
        raise ValueError("corpus, commands or tokenizer version changed")
    for k in ("os","python","sqlite","rg","git"):
        if before[k]!=after[k]:
            print("Environment changed:",k,file=sys.stderr)
    print("metric,baseline,candidate,absolute_delta")
    for key in old:
        print(f"{key},{old[key]:.3f},{new[key]:.3f},{new[key]-old[key]:+.3f}")
