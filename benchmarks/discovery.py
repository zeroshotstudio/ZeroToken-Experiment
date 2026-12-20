"""Follow-up: recover the passage containing an anchor without supplying a path."""
import argparse
import json
from pathlib import Path
import tempfile
import shutil
import re
from run import ARTIFACT, TOOL, Trial, require, sha
from corpus import prepare, SOURCES

# Hand-selected, unique literal anchors. No input path, heading, or section ID.
ANCHORS = {
    "httpx":["#3023","#2852"],
    "pip":["exceed its search depth","changes by redistributors"],
    "mkdocs":["issue trackers","Catalog of third-party plugins"],
    "pydantic":["#11698","#11666"],
}
AWK = r'/^#+[[:space:]]/{if(NR>n)exit;s=""}{s=s $0 ORS}END{printf "%s",s}'


def truth(root, anchor):
    matches=[]
    for p in root.rglob("*.md"):
        text=p.read_text()
        if anchor in text:
            matches.append((p,text))
    require(len(matches)==1,"anchor not unique")
    path,text=matches[0]
    pos=text.index(anchor)
    heads=[m.start() for m in re.finditer(r"^#{1,6}[ \t]+",text,re.M)]
    start=max(k for k in heads if k<=pos)
    end=min(k for k in [*heads,len(text)] if k>pos)
    return path.relative_to(root).as_posix(),text[start:end]


def test(t):
    t.init()
    t.setup()
    for seq,anchor in enumerate(ANCHORS[t.project]):
        expected_path, passage=truth(t.root,anchor)
        methods=["zt","shell"]
        if (seq+t.number)%2:
            methods.reverse()
        for method in methods:
            if method=="shell":
                rows=t.invoke("locate",method,["rg","-nH","-F","-g","*.md",anchor,"."],seq+1)
                name,line,_=rows.strip().split(":",2)
                out=t.invoke("read",method,["awk","-v",f"n={line}",AWK,name],seq+1)
            else:
                raw=t.invoke("locate",method,TOOL+["search",anchor,"--compact","--glob","**/*.md"],seq+1)
                result=json.loads(raw)
                require(len(result["matches"])==1,"unexpected match count")
                match=result["matches"][0]
                name=match["path"]
                out=json.loads(t.invoke("read",method,TOOL+["section",name,str(match["section"])],seq+1))["content"]
            require(Path(name).as_posix()==expected_path and out==passage,"wrong source span")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("artifact",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--archives",type=Path)
    p.add_argument("--trials",type=int,default=5)
    p.add_argument("--expected-artifact",default=ARTIFACT)
    a=p.parse_args()
    if a.output.exists():
        raise FileExistsError(a.output)
    require(sha(a.artifact.read_bytes())==a.expected_artifact,"wrong artifact")
    results=[]
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d)/"sources"
        folder.mkdir()
        for project,(url,_) in SOURCES.items():
            if a.archives:
                filename=url.split("/")[-1]
                shutil.copyfile(a.archives/filename,folder/filename)
            prepare(folder,project)
        for k in range(a.trials):
            for project in ANCHORS:
                with tempfile.TemporaryDirectory() as tmp:
                    trial=Trial(Path(tmp),project,k,folder/project,a.artifact)
                    test(trial)
                    results.append(trial.record())
                    print("passed",k+1,project,flush=True)
    a.output.write_text(json.dumps({"artifact":a.expected_artifact,"runs":results},indent=2)+"\n")
