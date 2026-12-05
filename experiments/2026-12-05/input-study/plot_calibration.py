"""Plot paired changes in actual model input tokens for seven sensor inputs."""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np

HERE = Path(__file__).resolve().parent
LABELS = {"rgb_left":"Left RGB", "rgb_right":"Right RGB", "wrist_rgb":"Wrist RGB",
          "depth":"Wrist depth", "thermal":"Thermal", "audio":"Audio", "tactile":"Both pads"}
PHASES = {"before_contact":("Before contact","#257289",-0.18),
          "peak_bilateral":("Peak bilateral load","#ac4c28",0),
          "first_observed_unloaded":("After unloading","#51488b",.18)}


def main():
    with (HERE/"subscription-receipts.csv").open() as source:
        rows = list(csv.DictReader(source))
    if len(rows) != 121:
        raise ValueError("The eleven matched inputs must be complete")
    fig, ax = plt.subplots(figsize=(7.1,2.9),layout="constrained")
    for i,(group,label) in enumerate(LABELS.items()):
        for phase,(_,ink,shift) in PHASES.items():
            values = [int(r["delta_input_tokens"]) for r in rows if r["variant"]==group and r["phase"]==phase]
            xs = i+shift+np.linspace(-.035,.035,len(values))
            ax.scatter(xs, values, s=17, facecolor=ink, alpha=.75, linewidth=.3, edgecolor="white", zorder=3)
    ax.set(xticks=range(7),xticklabels=LABELS.values(),ylabel="Additional input tokens", xlim=(-.57,6.57))
    ax.grid(axis="y",color="#dce3df",linewidth=.65)
    ax.axhline(0,color="#53635e",lw=.9)
    for edge in ("top","right"):ax.spines[edge].set_visible(False)
    ax.tick_params(labelsize=8)
    ax.legend(handles=[Line2D([],[],linestyle="",marker="o",color=ink,markersize=5,label=name)
                       for name,ink,_ in PHASES.values()],loc="lower center",bbox_to_anchor=(.5,1),
              ncol=3,frameon=False,fontsize=8)
    fig.savefig(HERE/"sensor-token-cost.pdf")
    fig.savefig(HERE.parents[2]/"docs/sensing-feedback/sensor-token-cost.png",dpi=190)
    plt.close(fig)


if __name__ == "__main__":
    main()
