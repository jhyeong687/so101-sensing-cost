"""Align the recorded tip clearance and measured pad load to command issue for a matched failure."""
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE=Path(__file__).resolve().parent


def main():
    with (HERE/"contact-probes.csv").open() as f:
        records=list(csv.DictReader(f))
    summaries=json.loads((HERE/"contact-audit.json").read_bytes())
    fig,axes=plt.subplots(2,1,figsize=(6.4,3.9),sharex=True,layout="constrained")
    for position,label,color in (("original_side","Side approach","#126c45"),("offset_low","Low side approach","#a54c08")):
        case=next(x for x in summaries if x["position"]==position and x["delay_s"]==0)
        data=[r for r in records if int(r["id"])==case["id"]]
        times=np.array([float(r["sim_s"])-case["command_s"] for r in data])
        tip=[float(r["tip_clearance_mm"]) for r in data]
        load=[float(r["left_pad_Fz_N"]) for r in data]
        axes[0].plot(times,tip,color=color,lw=1.7,label=label)
        axes[1].plot(times,load,color=color,lw=1.4)
        if position=="offset_low":
            contact=np.array([r["strip_cup_contact"]=="True" for r in data])
            axes[0].fill_between(times,0,1,where=contact,color="#deb774",alpha=.22,
                                 transform=axes[0].get_xaxis_transform(),label="Strip–cup solid contact (low side)")
    axes[0].axhline(0,color="#34423b",ls=":",lw=1)
    axes[0].set_ylabel("Tip above water (mm)")
    axes[0].legend(loc="upper center",bbox_to_anchor=(.5,1.37),frameon=False,ncol=3,fontsize=7.5)
    axes[1].set_ylabel("Left pad load (N)")
    axes[1].set_xlabel("Time since dip command (s)")
    axes[1].set_xlim(-.02,2.75)
    for ax in axes:
        ax.tick_params(labelsize=8)
        ax.grid(axis="y",color="#dce3e0",lw=.6)
        ax.spines[["right","top"]].set_visible(False)
    fig.savefig(HERE/"tip-contact.pdf",bbox_inches="tight")
    fig.savefig(HERE/"tip-contact.png",dpi=180,bbox_inches="tight")
    plt.close(fig)


if __name__=="__main__":
    main()
