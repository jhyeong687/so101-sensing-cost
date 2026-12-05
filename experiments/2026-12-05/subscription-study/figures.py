"""Plot the paired robot outcomes and measured service waits on their original units."""
import csv
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TASKS = ("can_transfer","thermal_window","warm_transfer","dropper")


NAMES = {"can_transfer":"Thin can","thermal_window":"Test strip","warm_transfer":"Rigid container","dropper":"Dropper"}
COLORS = {"can_transfer":"#006b70","thermal_window":"#b04d16","warm_transfer":"#4a57a0","dropper":"#9b3d70"}
WEB = ROOT/"docs/sensing-feedback"
ARMS = ["A","C","E"]


def save(fig, name, out, public):
    fig.savefig(out/(name+".pdf"))
    fig.savefig(public/(name+".png"), dpi=200, facecolor="white")
    plt.close(fig)


def plot(rows, calls, out, public):
    plt.rcParams.update({"font.size":8,"axes.spines.top":False,"axes.spines.right":False,"axes.labelcolor":"#283431",
        "axes.edgecolor":"#7a847d","xtick.color":"#283431","ytick.color":"#283431",
        "pdf.fonttype":42,"font.family":"DejaVu Sans"})
    fig, axes = plt.subplots(1,2,figsize=(7.2,2.6),layout="constrained")
    for ax, field, title in zip(axes, ("calls","estimated_usd"),("Model calls per episode","Receipt-based estimate (USD)")):
        for j,seed in enumerate(sorted({r["seed"] for r in rows})):
            data = {r["condition"]:r for r in rows if r["seed"]==seed}
            ink = COLORS[next(iter(data.values()))["task"]]
            # A small, fixed offset keeps equal integer counts for neighboring scenes visible.
            shift = ((j%4)-1.5)*.026
            xx = np.arange(3)+shift
            values = [data.get(a,{}).get(field,np.nan) for a in ARMS]
            ax.plot(xx,values,color=ink,alpha=.4,linewidth=.9)
            for x,a,y in zip(xx,ARMS,values):
                if a not in data or y is None: continue
                ax.scatter(x,y,marker="o" if data[a]["outcome"]=="success" else "X",
                           color=ink,s=18,alpha=.9,zorder=3)
        ax.set(xticks=[0,1,2],xticklabels=["A · all","C · separate","E · endpoint"],ylabel=title,xlim=(-.24,2.24))
        ax.grid(axis="y",alpha=.18)
    handles=[Line2D([0],[0],color=COLORS[t],marker="o",ms=4,lw=.8,label=NAMES[t]) for t in TASKS]
    handles.append(Line2D([0],[0],marker="X",ls="none",color="#39423b",ms=5,label="Unsuccessful"))
    fig.legend(handles=handles,loc="outside upper center",ncol=5,frameon=False,columnspacing=1)
    save(fig,"registered-comparison",out,public)
    fig,ax=plt.subplots(figsize=(6.8,2.55),layout="constrained")
    positions = [(c,m) for c in ("pilot","registered") for m in (False,True)]
    for i,(cohort,flag) in enumerate(positions):
        values = sorted(r["wall_s"] for r in calls if r["cohort"]==cohort and r["http429"]==flag)
        if not values: continue
        x=i+np.random.default_rng(20261205+i).uniform(-.13,.13,len(values))
        ink="#aa491b" if flag else "#006b70"
        ax.scatter(x,values,s=10,alpha=.44,color=ink,edgecolors="none")
        ax.hlines(np.median(values),i-.22,i+.22,color="#182522",linewidth=2.1,zorder=4)
    labels=[("Pilot" if c=="pilot" else "Registered")+"\n"+("429 logged" if f else "No 429 logged")+" · n="+
            str(sum(r["cohort"]==c and r["http429"]==f for r in calls)) for c,f in positions]
    ax.set(ylabel="Seconds per invocation (log scale)",xticks=range(4),xticklabels=labels,yscale="log",xlim=(-.5,3.5))
    ax.grid(axis="y",alpha=.2,which="major")
    save(fig,"transport-waits",out,public)


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv)==2 else HERE
    out,public = (source,source) if source != HERE else (HERE,WEB)
    with (source/"episodes.csv").open() as f:
        rows=list(csv.DictReader(f))
    with (source/"call-latency.csv").open() as f:
        calls=list(csv.DictReader(f))
    for r in rows:
        r["seed"]=int(r["seed"])
        r["calls"]=int(r["calls"])
        r["estimated_usd"]=float(r["estimated_usd"]) if r["estimated_usd"] else np.nan
    for r in calls:
        r["wall_s"]=float(r["wall_s"])
        r["http429"]=r["http429"]=="True"
    if source == HERE and len(rows)!=48:
        raise SystemExit("Expected 48 registered outcomes")
    plot(rows,calls,out,public)
