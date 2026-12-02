"""Build the report figures from the archived calls, images, and force samples."""
import base64
from io import BytesIO
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
from PIL import Image
from print_figure import publish_figure, publish_print_only

PAPER = Path(__file__).resolve().parent
ROOT = PAPER.parent
DATA = ROOT / "experiments/2026-12-02/data"
WEB = ROOT / "docs/research"
GREEN, INK, BLUE, GREY = "#517b18", "#172a24", "#2e7594", "#d6dfdb"
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "pdf.fonttype": 42, "font.family": "DejaVu Sans", "text.color": INK,
                     "svg.hashsalt": "so101-20261202"})

def save(fig, stem):
    publish_figure(fig, stem)
    plt.close(fig)

def save_variant(fig, stem, narrow):
    if narrow:
        publish_print_only(fig, stem)
    else:
        publish_figure(fig, stem, print_version=False)
    plt.close(fig)

def call_mix(narrow=False):
    with (DATA / "call-decomposition.csv").open() as f:
        ledger = list(csv.DictReader(f))
    fig, axes = plt.subplots(*( (2, 1) if narrow else (1, 2) ), figsize=(3.40, 2.52) if narrow else (7.05, 2.05), layout="constrained")
    for ax, columns, title in zip(axes, [("observe_calls", "other_calls"), ("observe_usd", "other_usd")],
                                 ["Decisions per condition", "Estimated cost (USD)"]):
        ax.set_title(title, loc="left", fontweight="bold", fontsize=10)
        for y, arm in enumerate(["C", "A"]):
            x = 0
            for key, color in zip(columns, [GREEN, GREY]):
                value = sum(float(r[key]) for r in ledger if r["condition"] == arm)
                ax.barh(y, value, left=x, height=.46, color=color)
                x += value
            ax.annotate(f"{x:.2f}" if "usd" in key else f"{x:.0f}", (x,y),
                        xytext=(3,0), textcoords="offset points", va="center", fontsize=8)
        ax.set_yticks([0,1], ["C", "A"]); ax.margins(x=.16, y=.32)
        ax.spines["left"].set_visible(False); ax.tick_params(axis="y", length=0)
        ax.grid(axis="x", alpha=.12); ax.set_axisbelow(True)
    fig.legend(labels=["Observation request", "Move, grip or finish"], handles=[Rectangle((0,0),1,1,color=GREEN),
               Rectangle((0,0),1,1,color=GREY)], loc="outside lower center", ncol=2, frameon=False)
    save_variant(fig, "decision-mix", narrow)

def thermal_evidence():
    case = "2026130200"
    audit = DATA / "agents/thermal_window"
    request = json.loads((audit / "call-005-thermal-crop.json").read_text())
    x,y = request["crop_origin_xy_px"]
    w,h = request["sent_resolution_px"]
    full = np.asarray(Image.open(WEB / "data/thermal-window-3p25-full.png").convert("RGB"))
    crop = np.asarray(Image.open(WEB / "data/thermal-window-3p25-crop.png").convert("RGB"))
    assert np.array_equal(full[y:y+h,x:x+w], crop)
    fig, axs = plt.subplots(1,3,figsize=(7.05,2.45),width_ratios=[full.shape[1]/full.shape[0],crop.shape[1]/crop.shape[0],2.75],layout="constrained")
    for ax, pixels, title in zip(axs,[full,crop],["A   Full frame", "C   Cup ROI"]):
        ax.imshow(pixels,interpolation="nearest"); ax.set_axis_off(); ax.set_title(title,fontsize=9)
    axs[0].add_patch(Rectangle((x-.5,y-.5),w,h,fill=False,color="white",linewidth=1))
    ax=axs[2]
    ax.set_title("First wet contact in simulation",loc="left",fontweight="bold",fontsize=10)
    for index,arm in enumerate(["C","A"]):
        d=json.loads((audit / "endpoint-checks" / (case+"-"+arm+".json")).read_text())["diagnostics"]
        crossing = d["true_first_crossing_s"]
        wet = d["first_wet_s"]
        ax.plot([crossing,wet],[index,index],color=GREY,lw=2)
        ax.scatter([wet],[index],s=36,color=GREEN,zorder=3)
        ax.annotate(f"{wet:.2f} s",(wet,index),xytext=(-2,8),textcoords="offset points",ha="right",fontsize=8)
    ax.axvline(crossing,color=BLUE,ls="--",lw=1)
    ax.text(crossing+.25,1.49,"34 °C crossing",color=BLUE,fontsize=8)
    ax.set(xlim=(0,16),ylim=(-.52,1.76),yticks=[0,1],yticklabels=["C","A"],xlabel="Simulation time (s)")
    ax.spines["left"].set_visible(False); ax.tick_params(axis="y",length=0)
    save(fig,"thermal-decision")

def tactile_evidence():
    folder=ROOT / "docs/media/astra/study/can_transfer/2026130400-C"
    with np.load(folder / "sensors.npz") as data:
        forces=data["force_xyz_N"][...,2]
        times=float(data["start_sim_s"])+np.arange(len(forces))/float(data["touch_hz"])
    positions=np.asarray(json.loads((folder / "forces.json").read_text())["positions_mm"])
    totals=forces.sum(axis=2)
    peak=np.argmax(totals.min(axis=1))
    colors=[GREEN,BLUE]
    fig,axes=plt.subplots(1,3,figsize=(7.05,2.6),width_ratios=[2.7,1,1],layout="constrained")
    ax=axes[0]
    for j,side in enumerate(["Left","Right"]):
        ax.plot(times,totals[:,j],color=colors[j],ls=["-","--"][j],lw=1.25,label=side)
    ax.axvline(times[peak],color=INK,lw=.7,ls=":")
    ax.legend(frameon=False,fontsize=8,loc="upper left")
    ax.set(xlabel="Simulation time (s)",ylabel="Normal force (N)",ylim=(0,max(totals.max()*1.35,.6)))
    ax.set_title("Thin-can transfer · condition C",loc="left",fontweight="bold",fontsize=10)
    max_force=forces[peak].max()
    for j,side in enumerate(["Left","Right"]):
        ax=axes[j+1]
        signal=forces[peak,j]
        ax.scatter(*positions[:,:2].T,s=6,color=GREY)
        mask=signal>0
        ax.scatter(*positions[mask,:2].T,s=100*signal[mask]/max_force,c=colors[j],alpha=.85)
        ax.set(aspect="equal",xlim=(-15,15),ylim=(-4,33),xticks=[],yticks=[])
        ax.set_title(f"{side} · {totals[peak,j]:.2f} N",fontsize=8.5)
        ax.set_xlabel(f"{times[peak]:.2f} s",fontsize=8)
        for spine in ax.spines.values(): spine.set_visible(False)
    save(fig,"bilateral-grasp")

def decision_clocks(narrow=False):
    path = DATA.parent / "presentation/comparison.csv"
    with path.open(newline="") as stream:
        ledger = list(csv.DictReader(stream))
    tasks = ["warm_transfer", "thermal_window", "dropper", "can_transfer"]
    labels = ["Rigid container", "Thermal strip", "Dropper", "Thin can"]
    fig, axes = plt.subplots(*( (2, 1) if narrow else (1, 2) ), figsize=(3.40, 3.20) if narrow else (7.05, 2.22), layout="constrained")
    for ax, key, scale, title in zip(axes, ["model_wall_s", "simulation_s"], [60, 1],
                                     ["Summed model waits (min)", "Simulated episode duration (s)"]):
        by_arm = {arm: [float(next(r[key] for r in ledger if r["task"] == task and r["condition"] == arm))/scale
                        for task in tasks] for arm in ("A","C")}
        for j, (val_a, val_c) in enumerate(zip(by_arm["A"],by_arm["C"])):
            ax.plot([val_a,val_c],[j,j],color=GREY,lw=1.4,zorder=1)
            for arm, value, color, marker, left in [("A", val_a, INK, "o", val_a <= val_c),
                                                    ("C", val_c, GREEN, "D", val_c < val_a)]:
                ax.scatter(value,j,color=color,marker=marker,s=16,label=arm if j==0 else None,zorder=2)
                ax.annotate(f"{value:.1f}", (value,j),xytext=(-4 if left else 4,0),textcoords="offset points",
                            va="center",ha="right" if left else "left",fontsize=7)
        ax.set_xticks([0,25,50,75,100] if scale==60 else [0,5,10,15])
        ax.set_title(title, loc="left", fontsize=9, fontweight="bold")
        ax.set_yticks(np.arange(4), labels if narrow or ax is axes[0] else [""]*4)
        ax.set_ylim(3.55,-.55); ax.set_xlim(0, 120 if scale == 60 else 18)
        ax.spines["left"].set_visible(False); ax.tick_params(axis="y", length=0)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower center", ncol=2, frameon=False)
    save_variant(fig, "decision-clocks", narrow)

def decision_packet():
    bundle = json.loads((ROOT / "docs/media/astra-inputs/2026130400-C.json").read_text())
    packets = bundle["calls"][15]["images"]
    panels = []
    for channel, digest, stamp, origin in packets:
        with Image.open(BytesIO(base64.b64decode(bundle["images"][digest]))) as image:
            pixels = np.array(image.convert("RGB"))
        label = {"rgb_left": "Left RGB", "thermal": "Thermal"}[channel]
        source = {"latest": "New", "history": "Retained"}[origin]
        panels.append((pixels, f"{source} {label}  {stamp:.2f} s"))

    # Allocate each panel its native aspect ratio at one common physical height.
    width, margin, gutter = 3.42, .035, .12
    aspects = [pixels.shape[1] / pixels.shape[0] for pixels, _ in panels]
    image_height = (width - 2 * margin - gutter) / sum(aspects)
    height = image_height + .24
    fig = plt.figure(figsize=(width, height))
    left = margin
    for (pixels, title), aspect in zip(panels, aspects, strict=True):
        panel_width = image_height * aspect
        ax = fig.add_axes([left / width, .025 / height, panel_width / width, image_height / height])
        ax.imshow(pixels, interpolation="nearest")
        ax.set_title(title, loc="left", fontsize=8.0, pad=3)
        ax.set_axis_off()
        left += panel_width + gutter
    save(fig, "can-call-input")


def task_scenes():
    cases = [("warm_transfer", "2026130100", "Rigid container"), ("thermal_window", "2026130200", "Thermal strip"),
             ("dropper", "2026130300", "Metered dropper"), ("can_transfer", "2026130400", "Thin can")]
    fig, axes = plt.subplots(2, 2, figsize=(3.42, 2.48), layout="constrained")
    for ax, (task, seed, name) in zip(axes.flat, cases):
        folder = ROOT / "docs/media/astra/study" / task / (seed + "-C")
        record = json.loads((folder / "record.json").read_text())
        stamp = record["start_sim_s"] + record["peak_bilateral_media_s"]
        with Image.open(folder / "poster.webp") as poster:
            ax.imshow(poster.crop((20, 90, 724, 486)))
        ax.set_title(f"{name}  {stamp:.2f} s", fontsize=6.8, loc="left", pad=2)
        ax.set_axis_off()
    save(fig, "task-scenes")

if __name__ == "__main__":
    decision_packet()
    task_scenes()
    for narrow in (False, True):
        decision_clocks(narrow)
        call_mix(narrow)
    thermal_evidence()
    tactile_evidence()
