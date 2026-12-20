"""Generate self-contained GitHub SVG charts from the recorded observations."""
from html import escape
import json
from pathlib import Path
from statistics import median
import sys

from report import cost, subset, total

INK = "#f4f8fa"
MUTED = "#afc0ce"
GRID = "#30404f"
PAPER = "#101b26"
ZT = "#ffab73"
SHELL = "#5edbc9"
RAW = "#adbed9"
KEY = "o200k_base"


def fmt(n):
    return f"{n:,.0f}"


class Plot:
    def __init__(self, number, title, caption, height):
        self.items = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="{height}" viewBox="0 0 1000 {height}" role="img">',
            f'<title>{escape(title)}</title><desc>{escape(caption)}</desc>',
            f'<rect width="1000" height="{height}" rx="16" fill="{PAPER}"/>',
            '<g font-family="Arial, Helvetica, sans-serif">',
        ]
        self.text(38,42,number,17,ZT,700,mono=True)
        self.text(960,42,"ZEROTOKEN   /   0.1.1",16,MUTED,600,"end",True)
        self.text(38,88,title,32,INK,700)
        self.text(38,123,caption,20,MUTED)

    def text(self,x,y,label,size=19,fill=INK,weight=400,anchor="start",mono=False):
        face=' font-family="DejaVu Sans Mono, monospace"' if mono else ""
        self.items.append(f'<text x="{x:.2f}" y="{y:.2f}" fill="{fill}" font-size="{size}" '
                          f'font-weight="{weight}" text-anchor="{anchor}"{face}>{escape(str(label))}</text>')

    def bar(self,x,y,w,h,fill):
        self.items.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h}" rx="2" fill="{fill}"/>')

    def line(self,x,y,endx,endy,color=GRID):
        self.items.append(f'<path d="M{x:.2f} {y:.2f} L{endx:.2f} {endy:.2f}" stroke="{color}" stroke-width="1.5"/>')

    def save(self,out):
        out.write_text("\n".join([*self.items,"</g>","</svg>"])+"\n")


def draw(data,out):
    if data["trials"] != 5 or data["artifact"] != "4e931054d518a0c678534febb18eb2d1c6e58d381bf1fd1767c2a6575405fe64":
        raise ValueError("These release charts require the 0.1.1 executable and five complete trials")
    out.mkdir(exist_ok=True,parents=True)
    public = [r for r in data["runs"] if r["project"] in ("pip","pydantic","httpx","mkdocs")]
    def cumulative(method,step):
        return median(sum(cost(r,KEY,method,step) for r in public if r["trial"]==i)
                      for i in range(data["trials"]))

    g = Plot("01   /   CUMULATIVE TOKENS","The gap grew with use",
             "Four projects combined  ·  Median across five runs  ·  Lower is better",544)
    x=lambda i:108+650*i/13
    y=lambda v:444-278*v/15000
    for v in range(0,15001,3000):
        g.line(108,y(v),762,y(v))
        g.text(89,y(v)+6,fmt(v),17,MUTED,400,"end",True)
    for i in [0,3,6,9,12,13]:
        g.text(x(i),478,str(i),18,MUTED,400,"middle",True)
    g.text(108,518,"Tasks per project     /     0 includes setup     /     13 includes a file edit",18,MUTED)
    for method,colour,name in (("zt",ZT,"ZeroToken"),("shell",SHELL,"Shell")):
        values=[cumulative(method,i) for i in range(14)]
        assert max(values)<=15000
        coords=" ".join(f"{x(i):.2f},{y(v):.2f}" for i,v in enumerate(values))
        g.items.append(f'<polyline points="{coords}" stroke="{colour}" stroke-width="4" fill="none" stroke-linejoin="round"/>')
        for i,v in enumerate(values):
            g.items.append(f'<circle cx="{x(i):.2f}" cy="{y(v):.2f}" r="5" stroke="{PAPER}" stroke-width="2" fill="{colour}"/>')
        g.text(790,y(values[-1])-6,name,21,colour,600)
        g.text(790,y(values[-1])+29,fmt(values[-1]),30,INK,700)
        if method=="zt":
            g.text(x(0)+6,y(values[0])-20,fmt(values[0]),18,colour,700)
    g.save(out/"cumulative.svg")

    g=Plot("02   /   DOCUMENT RETRIEVAL","The baseline changes the conclusion",
           "Four sections per file, including startup  ·  Each panel has its own token scale",622)
    for i,(project,label) in enumerate([("pydantic","Pydantic"),("httpx","HTTPX"),("pip","pip"),("mkdocs","MkDocs")]):
        group=[r for r in public if r["project"]==project]
        x0=38+480*(i%2)
        y0=180+214*(i//2)
        g.line(x0,y0-30,x0+435,y0-30)
        g.text(x0,y0+5,label,23,INK,700)
        whole=median(total(subset(r,"full_file"),KEY) for r in group)
        def select(r,method):
            return total([v for v in subset(r,"section") if v["method"]==method],KEY)
        zt=median(cost(r,KEY,"zt",0)+select(r,"zt") for r in group)
        awk=median(select(r,"shell") for r in group)
        biggest=max(whole,zt,awk)
        for k,(label,v,colour) in enumerate([("Full file",whole,RAW),("ZeroToken",zt,ZT),("awk",awk,SHELL)]):
            y1=y0+46+43*k
            g.text(x0,y1,label,19,colour,600)
            g.bar(x0+118,y1-14,214*v/biggest,14,colour)
            g.text(x0+432,y1,fmt(v),21,INK,600,"end",True)
    g.line(38,566,954,566)
    g.text(38,601,"Full file counts one read. Both section methods returned the requested text exactly.",18,MUTED)
    g.save(out/"sections.svg")

    g=Plot("03   /   LOOKUP LATENCY","After the cooldown, the same lookup slowed down",
           "Synthetic Git worktrees  ·  Median milliseconds per CLI call  ·  Five runs",446)
    maximum=max(800,max(row["wall_ms"] for r in data["runs"] if r["project"] in ("1000","10000")
                        for row in subset(r,"warm_query expired_query")))
    for i,(size,label) in enumerate([("1000","1,000 files"),("10000","10,000 files")]):
        group=[r for r in data["runs"] if r["project"]==size]
        vals=[median(subset(r,phase)[0]["wall_ms"] for r in group) for phase in ("warm_query","expired_query")]
        top=194+i*125
        g.text(38,top+18,label,22,INK,700)
        for j,(label,colour) in enumerate([("Warm",SHELL),("After 1.6 s",ZT)]):
            v=vals[j]
            y0=top+40*j
            g.text(223,y0,label,19,colour,600)
            w=v*470/maximum
            g.bar(344,y0-16,w,16,colour)
            g.text(356+w,y0,f"{v:,.1f} ms",19,INK,600)
    g.text(38,419,"The 1.6-second wait is excluded. Both calls returned the same path.",18,MUTED)
    g.save(out/"latency.svg")


if __name__=="__main__":
    draw(json.loads(Path(sys.argv[1]).read_text()),Path(sys.argv[2]))
