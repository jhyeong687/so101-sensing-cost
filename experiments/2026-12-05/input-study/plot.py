"""Render publication and web versions of the aggregate seven-group comparison."""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
with (HERE / "group-summary.csv").open() as f:
    data = {(r["arm"], r["group"]): r for r in csv.DictReader(f) if r["task"] == "all"}
axis_groups = {"rgb_left": "Left RGB", "rgb_right": "Right RGB", "wrist_rgb": "Wrist RGB",
               "depth": "Depth", "thermal": "Thermal", "audio": "Audio", "tactile": "Tactile (both pads)"}
teal, light, orange = "#126b72", "#94ced0", "#ad591e"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42})
fig, (a, b) = plt.subplots(1, 2, figsize=(8.2, 3.6), sharey=True,
                           gridspec_kw={"width_ratios": [1.05, 1]}, layout="constrained")
for i, (group, label) in enumerate(axis_groups.items()):
    values = data["C", group]
    new, retained = int(values["first_submitted_latest"]), int(values["history_only"])
    # In these C packets, latest and history never carried the same group simultaneously.
    assert new + retained == int(values["submitted"])
    a.barh(i, new, height=.48, color=teal)
    a.barh(i, retained, left=new, height=.48, color=light)
    a.text(new + retained + 1, i, str(new + retained), fontsize=8, va="center")
    x1, x2 = [float(data[arm, group]["source_payload_share_pct"]) for arm in ("A", "C")]
    b.plot([x1, x2], [i, i], color="#b7bfbe", lw=1.7, zorder=2)
    b.scatter(x1, i, s=37, facecolor="white", edgecolor=orange, linewidth=1.4, zorder=3)
    b.scatter(x2, i, s=14, color=teal, zorder=4)
a.set_title("When a sensor reached the model", loc="left", fontweight="bold", pad=12)
b.set_title("Share of sensor payload bytes", loc="left", fontweight="bold", pad=12)
a.set(yticks=list(range(len(axis_groups))), yticklabels=list(axis_groups.values()), xlim=(0, 63),
      xticks=[0, 10, 20, 30, 40, 50, 60], xlabel="Selective decisions carrying the sensor (of 71)")
a.invert_yaxis()
b.set(xlim=(-2, 84), xticks=[0, 20, 40, 60, 80], xlabel="PNG + compact sensor values (%)")
for ax in (a, b):
    ax.spines[["right", "top", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#859490")
    ax.grid(axis="x", color="#e2e7e5", lw=.7)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
a.legend(handles=[Patch(color=teal, label="New sample"), Patch(color=light, label="History only")],
         loc="upper left", bbox_to_anchor=(-.02, -.20), ncol=2, frameon=False, fontsize=8)
b.legend(handles=[Line2D([], [], marker="o", color=orange, markerfacecolor="white", lw=0,
                         markersize=6, label="All (A)"),
                  Line2D([], [], marker="o", color=teal, lw=0, markersize=4, label="Selective (C)")],
         loc="upper left", bbox_to_anchor=(-.02, -.20), ncol=2, frameon=False, fontsize=8)
fig.savefig(HERE / "seven-inputs.pdf", metadata={"CreationDate": None, "ModDate": None})
fig.savefig(HERE / "seven-inputs.png", dpi=200)
