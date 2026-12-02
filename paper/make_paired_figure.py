"""Render the paired pilot figure from the frozen episode ledgers (requires Matplotlib)."""

import csv
import json
from decimal import Decimal
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from print_figure import publish_figure

PAPER = Path(__file__).resolve().parent
DATA = PAPER.parent / "experiments" / "2026-12-02" / "data"
TASKS = {
    "warm_transfer": "Rigid transfer",
    "thermal_window": "Thermal test strip",
    "dropper": "Single-drop dispensing",
    "can_transfer": "Thin-can transfer",
}
INK = "#172320"
ACCENT = "#517b18"
PALE = "#D5DEDB"


def read_pairs():
    assignments = json.loads((DATA / "presentation-scope.json").read_text())["task_pairs"]
    if set(assignments) != set(TASKS):
        raise ValueError("The figure requires the four tasks in the frozen pilot.")
    pairs = []
    for task, name in TASKS.items():
        ledger = DATA / "agents" / task / "transport-episodes.csv"
        with ledger.open(newline="") as stream:
            rows = [r for r in csv.DictReader(stream) if int(r["seed"]) == assignments[task]["seed"]]
        if sorted(r["condition"] for r in rows) != ["A", "C"]:
            raise ValueError(f"{task}: expected exactly one A/C pair.")
        arms = {}
        for row in rows:
            calls = int(row["calls"])
            if int(row["usage_receipts"]) != calls:
                raise ValueError(f"{task}: missing receipts for {row['condition']}.")
            arms[row["condition"]] = (Decimal(row["estimated_usd"]), calls)
        pairs.append((name, arms))
    return pairs


def draw():
    pairs = read_pairs()
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8.5, "text.color": INK,
        "axes.labelcolor": INK, "xtick.color": INK, "ytick.color": INK,
        "pdf.fonttype": 42,
    })
    fig, axes = plt.subplots(1, 2, figsize=(7.05, 2.50), gridspec_kw={"width_ratios": [1.18, 1]})
    fig.subplots_adjust(left=.208, right=.987, bottom=.16, top=.75, wspace=.18)
    specs = [
        ("Estimated episode cost (USD)", [0, .5, 1, 1.5], 1.65),
        ("Model calls per episode", [0, 5, 10, 15, 20, 25], 25.5),
    ]
    for column, (ax, (title, ticks, xmax)) in enumerate(zip(axes, specs, strict=True)):
        ax.set_title(title, loc="left", fontsize=9.1, fontweight="bold", pad=7)
        ax.set(xlim=(0, xmax), ylim=(3.48, -.48), xticks=ticks, yticks=range(len(pairs)))
        ax.set_yticklabels([name for name, _ in pairs] if column == 0 else [])
        ax.tick_params(axis="both", length=0, pad=5)
        ax.tick_params(axis="x", labelsize=7.8)
        for side in ("top", "left", "right"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(PALE)
        ax.grid(axis="x", color=PALE, linewidth=.55, zorder=0)
        ax.set_axisbelow(True)
        for y, (_, arms) in enumerate(pairs):
            a, c = arms["A"][column], arms["C"][column]
            ax.plot([a, c], [y, y], color="#8C9C97", linewidth=1.5, zorder=2)
            ax.plot(a, y, "o", mec="#233547", mfc="white", mew=1.25, ms=5.2, zorder=3)
            ax.plot(c, y, "D", mec=ACCENT, mfc=ACCENT, ms=4.7, zorder=3)
            # Put the labels on the outer ends, independent of the ordering of A and C.
            for value, left in ((a, a <= c), (c, c < a)):
                label = f"{value:.3f}" if column == 0 else str(value)
                ax.annotate(label, (value, y), xytext=(-5.4 if left else 5.4, 0),
                            textcoords="offset points", ha="right" if left else "left",
                            va="center", fontsize=8.1,
                            bbox={"facecolor": "white", "edgecolor": "none", "pad": .35})
    handles = [
        Line2D([], [], marker="o", ls="none", mec="#233547", mfc="white", mew=1.25, ms=5.5),
        Line2D([], [], marker="D", ls="none", mec=ACCENT, mfc=ACCENT, ms=5),
    ]
    fig.legend(handles, ["A   All sensors", "C   Selective sensing"], loc="upper left",
               bbox_to_anchor=(.202, .995), ncol=2, handlelength=.9, handletextpad=.5,
               borderaxespad=0, columnspacing=2.1, frameon=False, fontsize=8.4)
    publish_figure(fig, "paired-cost")
    plt.close(fig)


if __name__ == "__main__":
    draw()
