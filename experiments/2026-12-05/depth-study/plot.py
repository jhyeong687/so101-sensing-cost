"""Paired native images and contact outcomes for the first held-out pair."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from display import display_depth

HERE = Path(__file__).resolve().parent
d = json.loads((HERE/"evaluation.json").read_text())
fig = plt.figure(figsize=(9.3, 5.0))
gs = fig.add_gridspec(2, 3, width_ratios=[1.1, 1.1, 1.24],
                      left=.11,right=.98,top=.85,bottom=.17,wspace=.24,hspace=.15)
colors = plt.get_cmap("viridis").copy()
colors.set_over("#34414b")
colors.set_bad("#a8b1b6")
seed = min(s["seed"] for s in d["scenes"])
for j, case in enumerate(s for s in d["scenes"] if s["seed"]==seed):
    original = HERE/case["files"]
    rgb = np.asarray(Image.open(original.with_suffix(".png")))
    depth = np.load(original.with_suffix(".npz"))["rgb_registered_axial_m"]
    depth=display_depth(depth)
    region = np.s_[77:283,157:483]
    ar = fig.add_subplot(gs[j,0])
    ar.imshow(rgb[region], interpolation="nearest")
    ar.set_ylabel(("Near slot", "Far slot")[j], weight="bold")
    ad = fig.add_subplot(gs[j,1])
    im = ad.imshow(depth[region]*1000, cmap=colors, vmin=250,vmax=450,interpolation="nearest")
    for ax in [ar,ad]:
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values(): s.set_visible(False)
    trial = {r["policy"]:r for r in d["trials"] if r["seed"]==seed and r["level"]==j}
    actual_depth = trial["native"]["observed_estimate_m"]*1000
    ad.text(.5,.08,f"{actual_depth:.1f} mm",ha="center",va="center",color="white",transform=ad.transAxes,
            bbox=dict(facecolor="#17232d",edgecolor="none",pad=2))
    aa = fig.add_subplot(gs[j,2])
    aa.axvspan(3,9,color="#d6efdf",zorder=-1)
    names = ["native","registered_palette","paired_swap","rgb_only"]
    labels = ["Depth", "PNG", "Swap", "RGB"]
    for i,(name,label) in enumerate(zip(names,labels)):
        result = trial[name]
        value = result["peak_stroke_mm"]
        aa.hlines(i,0,value,color="#778690",lw=1.2)
        aa.scatter(value,i,s=36,c="#187453" if result["outcome"]=="success" else "#b65033",
                   marker="o" if result["outcome"]=="success" else "x")
    aa.set(ylim=(3.5,-.5),yticks=range(4),yticklabels=labels,xlim=(-.8,20),xticks=[0,3,6,9,12,15,18])
    aa.tick_params(axis="both",labelsize=8)
    aa.spines[["top","right"]].set_visible(False)
    if j==0:
        for a,t in zip((ar,ad,aa), ("Wrist RGB", "RGB-aligned depth", "Physical peak stroke")):
            a.set_title(t,fontsize=12,weight="semibold",pad=9)
        aa.tick_params(labelbottom=False)
    else:
        aa.set_xlabel("Travel of target (mm)",fontsize=9)
cbar = fig.colorbar(im,cax=fig.add_axes([.355,.075,.205,.016]),orientation="horizontal",extend="max")
cbar.set_ticks([250,350,450])
cbar.ax.tick_params(labelsize=8)
cbar.set_label("Axial depth (mm)", fontsize=9)
fig.suptitle("Identical wrist appearance, different contact distance",fontsize=17,weight="bold",x=.51,y=.97)
fig.text(.66,.055,"Corrected contact solver · fixed held-out pair",fontsize=7.5,color="#47535b")
fig.savefig(HERE/"depth-contact-pair.png",dpi=200,facecolor="white")
fig.savefig(HERE/"depth-contact-pair.pdf",facecolor="white")
