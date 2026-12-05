"""Validate matched geometry/clock assignments, summarize success and save the sensor-view figure."""
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from PIL import Image

HERE = Path(__file__).resolve().parent
POSITIONS = ("original_side", "center_hover", "offset_low")
NAMES = ["Side approach", "Over the cup", "Low side approach"]


def figure():
    folder = HERE / "geometry"
    records = {r["position"]: r for r in json.loads((folder/"views.json").read_bytes())}
    figure, axs = plt.subplots(2, 3, figsize=(7.3, 3.45), gridspec_kw={"height_ratios":[1.3, 1]})
    for i, p in enumerate(POSITIONS):
        rec = records[p]
        top, bottom = axs[0,i], axs[1,i]
        top.imshow(Image.open(folder/f"{p}-rgb.png"))
        top.set_title(NAMES[i], fontsize=10, loc="left")
        bottom.imshow(Image.open(folder/f"{p}-ir.png"), interpolation="nearest")
        bottom.add_patch(Rectangle((13.5,9.5),4,4,fill=False,color="white",lw=.7))
        bottom.set_xlabel(f"ROI {rec['apparent_C']:.1f} °C   ·   {100*rec['roi_visible_ray_fraction']:.0f}% rays to water", fontsize=7.5)
        for ax in (top,bottom):
            ax.set_xticks([])
            ax.set_yticks([])
            ax.spines[:].set_visible(False)
    sample = records[POSITIONS[0]]
    figure.text(.015,.955,f"Matched MuJoCo scene at {sample['t_s']:.2f} s    ·    Water surface {sample['model_surface_C']:.2f} °C",
                fontsize=10, weight="bold")
    figure.subplots_adjust(left=.01,right=.99,bottom=.18,top=.83,wspace=.05,hspace=.03)
    figure.text(.285,.055,"Infrared scale   18 °C",fontsize=7.5,ha="right")
    legend=figure.add_axes([.296,.06,.26,.016])
    legend.imshow(Image.open(folder/"thermal-scale.png"),aspect="auto")
    legend.set_axis_off()
    figure.text(.57,.055,"38 °C   ·   Box marks cup ROI",fontsize=7.5)
    figure.savefig(HERE/"staging-views.pdf",bbox_inches="tight")
    figure.savefig(HERE/"staging-views.png",dpi=200,bbox_inches="tight")
    plt.close(figure)


def main():
    with (HERE/"assignments.csv").open() as f:
        assignments = list(csv.DictReader(f))
    rows = [json.loads(line) for line in (HERE/"trials.jsonl").read_text().splitlines()]
    assert len(rows)==len(assignments)==72
    seeds = defaultdict(list)
    for r,p in zip(rows,assignments):
        for key in ("id","seed","delay_s","monitor_start_s"):
            assert float(r[key])==float(p[key])
        assert (r["profile"],r["position"])==(p["profile"],p["position"])
        assert r["ready_s"] <= r["monitor_start_s"] <= r["event_or_deadline_s"]
        assert r["success"] == bool(r["legacy_success"] and (
            r["hot_entry"] if r["true_crossing_s"] is not None else r["first_wet_s"] is None))
        seeds[r["seed"]].append(r)
    for group in seeds.values():
        assert len(group)==6
        for field in ("post_pick_sha256","monitor_start_s","pulse_center_s","pulse_peak_C"):
            assert len({r[field] for r in group})==1
        for position in POSITIONS:
            matched=[r for r in group if r["position"]==position]
            for field in ("event","event_or_deadline_s","reply_C","roi_visible_ray_fraction","ready_s"):
                assert len({r[field] for r in matched})==1
    counts=[]
    pairs=[]
    for delay in (0.,.5):
        for p in POSITIONS:
            group=[r for r in rows if (r["position"],r["delay_s"])==(p,delay)]
            heated=[r for r in group if r["true_crossing_s"] is not None]
            travel=[r["first_wet_s"]-r["command_s"] for r in group if r["first_wet_s"] is not None and r["command_s"] is not None]
            assert len(group)==12 and len(heated)==6
            counts.append(dict(position=p, delay_s=delay, scenes=len(group), trigger_count=sum(r["event"] for r in group),
                               true_heated=len(heated), hot_success=sum(r["success"] for r in heated),
                               dry_correct=sum(r["success"] for r in group if r["true_crossing_s"] is None),
                               cold_entries=sum(r["cold_entry"] for r in group), prewet=sum(r["prewet"] for r in group),
                               total_success=sum(r["success"] for r in group), median_stage_ready_s=median(r["ready_s"] for r in group),
                               median_roi_water_ray_percent=round(100*median(r["roi_visible_ray_fraction"] for r in group),2),
                               median_tip_clearance_mm=median(r["clearance_mm"] for r in group),
                               median_command_to_wet_s=round(median(travel),4) if travel else None))
            pairs.extend(dict(seed=r["seed"],profile=r["profile"],position=p,delay_s=delay,success=r["success"],
                              baseline_success=next(b["success"] for b in seeds[r["seed"]]
                                                    if b["position"]=="original_side" and b["delay_s"]==delay)) for r in group)
    for name, result in [("counts.csv",counts),("paired.csv",pairs)]:
        with (HERE/name).open("w",newline="") as f:
            w=csv.DictWriter(f,fieldnames=result[0],lineterminator="\n")
            w.writeheader()
            w.writerows(result)
    figure()
    print(f"Verified {len(rows)} matched rollouts, {len(seeds)} seeds")


if __name__ == "__main__":
    main()
