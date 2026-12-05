"""Verify data lineage and report held-out scores; optionally plot the paired observations."""
import csv
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(OUT.parents[1]/"depth-study"))
from display import display_depth

d=json.loads((OUT/"evaluation.json").read_text())
cases=d["cases"]
assert len(cases)==64 and len({c["seed"] for c in cases})==8
development=json.loads((OUT/"development.json").read_text())
assert not set(d["seeds"]) & set(development["seeds"])
summary=[]
for masked in (False,True):
    for changed in (False,True):
        subset=[c for c in cases if (c["initial"]!=c["final"])==changed and c["masked"]==masked]
        for policy in subset[0]["policies"]:
            results=[c["policies"][policy] for c in subset]
            counts={label:sum(r["outcome"]==label for r in results) for label in ["success","miss","overstroke","short"]}
            summary.append({"view":"slot" if masked else "open","stage_changed":changed,"policy":policy,
                            "n":len(subset),"revised":sum(r["revised"] for r in results),**counts})
for c in cases:
    stationary=next(s for s in cases if (s["seed"],s["masked"],s["initial"],s["final"])==(c["seed"],c["masked"],c["initial"],c["initial"]))
    assert c["pre"]==stationary["pre"]
    assert c["premature_contact_N"]==0 and c["policies"]["commit"]==c["policies"]["stale_depth"]
leakage=[]
for c in cases:
    if c["initial"]==c["final"]: continue
    fixed=next(s for s in cases if (s["seed"],s["masked"],s["initial"],s["final"])==(c["seed"],c["masked"],c["initial"],c["initial"]))
    with np.load(OUT/c["raw"]) as c_raw, np.load(OUT/fixed["raw"]) as f_raw:
        difference=np.abs(c_raw["after_rgb"].astype(int)-f_raw["after_rgb"].astype(int))
        leakage.append({"seed":c["seed"],"view":"slot" if c["masked"] else "open",
                        "initial":c["initial"],"post_different_rgb_pixels":int(np.any(difference!=0,axis=-1).sum()),
                        "max_8bit_channel_difference":int(difference.max())})
with (OUT/"rgb-leakage.csv").open("w") as fp:
    out=csv.DictWriter(fp,fieldnames=leakage[0].keys())
    out.writeheader()
    out.writerows(leakage)
assert all(r["post_different_rgb_pixels"]==0 for r in leakage if r["view"]=="slot")
with (OUT/"counts.csv").open("w") as fp:
    out=csv.DictWriter(fp,fieldnames=summary[0].keys())
    out.writeheader()
    out.writerows(summary)

from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
norm=Normalize(250,450)
cmap=plt.get_cmap("viridis").copy()
cmap.set_over("#636a71")
cmap.set_under("#636a71")
cmap.set_bad("#a7acac")
fig,axs=plt.subplots(2,4,figsize=(11,4.65),gridspec_kw={"wspace":.08,"hspace":.19})
fig.subplots_adjust(left=.10,right=.985,bottom=.17,top=.79)
for j,masked in enumerate([False,True]):
    case=next(c for c in cases if c["seed"]==d["seeds"][0] and c["initial"]==0 and c["final"]==1 and c["masked"]==masked)
    raw=np.load(OUT/case["raw"])
    for i,(phase,sensor) in enumerate([("initial","rgb"),("after","rgb"),("initial","registered_m"),("after","registered_m")]):
        ax=axs[j,i]
        a=raw[phase+"_"+sensor][79:281,150:490]
        if sensor=="rgb": ax.imshow(a,interpolation="nearest")
        else: ax.imshow(display_depth(a)*1000,cmap=cmap,vmin=250,vmax=450,interpolation="nearest")
        ax.set_xticks([]); ax.set_yticks([])
        for spine in ax.spines.values(): spine.set_visible(False)
        if i==0: ax.set_ylabel(["Visible edges","Inspection slot"][j],weight="bold")
        if j==0: ax.set_title(["Initial RGB","Approach RGB","Initial depth","Approach depth"][i],fontsize=12)
        if sensor!="rgb":
            reading=case["pre" if phase=="initial" else "post"]["depth_m"]*1000
            ax.text(.5,.06,f"{reading:.1f} mm",transform=ax.transAxes,ha="center",color="white",
                    bbox=dict(facecolor="#1c2833",edgecolor="none",pad=2),fontsize=9)
fig.suptitle("Re-observing a rack that moved during approach",fontsize=17,weight="bold",y=.97)
fig.text(.5,.865,"Same physical near-to-far transition  ·  first observation 0.000 s  ·  second observation 0.850 s",
         ha="center",fontsize=10)
fig.colorbar(ScalarMappable(norm=norm,cmap=cmap),cax=fig.add_axes([.35,.085,.30,.025]),
             orientation="horizontal",ticks=[250,350,450]).set_label("Axial depth (mm)",fontsize=9)
fig.savefig(OUT/"rack-recheck.png",dpi=185)
fig.savefig(OUT/"rack-recheck.pdf")
