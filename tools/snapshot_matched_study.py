"""Build the reviewer ledger from a checksummed, frozen copy of the submitted inputs."""
import argparse
import csv
import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

from observation_exposure import exposure
from paired_results import contrast
from study_scope import active_plan
from summarize_astra_study import episode, per_call

ROOT = Path(__file__).resolve().parents[1]
TASKS = {"warm_transfer":"Rigid transfer","thermal_window":"Thermal strip",
         "dropper":"Dispensing","can_transfer":"Thin-can transfer"}


def write_json(path, value):
    path.write_text(json.dumps(value,indent=2,allow_nan=False,ensure_ascii=False)+"\n")


def write_csv(path, rows):
    if not rows: return
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def latest_coverage(fresh, image_files, case):
    # None means this request did not carry a new-slot sample from that sensor.
    fields = {"latest_depth_valid_pixel_fraction": None}
    if "depth" in fresh:
        sample = fresh["depth"]
        with Image.open(case/image_files[sample["attachment"]-1]) as image:
            if "tile_px" in sample:
                x,y,w,h = sample["tile_px"]
                image = image.crop((x,y,x+w,y+h))
            pixels = np.asarray(image.convert("RGB"))
        fields["latest_depth_valid_pixel_fraction"] = float(np.any(pixels != sample["invalid_rgb"], axis=2).mean())
    for side in ("left","right"):
        sample = fresh.get("touch_"+side)
        active = None
        if sample is not None:
            if "nonzero_index_Fx_Fy_Fz_N" in sample:
                active = len(sample["nonzero_index_Fx_Fy_Fz_N"])
            else:
                active = sum(any(xyz) for xyz in sample["xyz_N"])
        fields["latest_touch_"+side+"_active_points"] = active
    return fields


def collect(source, out, timestamp, plan):
    spec=json.loads((source/"manifest.json").read_text())
    calls=[]; endpoints=[]; started=0
    for entry in plan:
        case=source/f"{entry['seed']}-{entry['condition']}"
        if not (case/"attempts.jsonl").is_file():continue
        started+=1
        read_log=lambda name:[json.loads(line) for line in (case/name).read_text().splitlines()] if (case/name).exists() else []
        turns=read_log("turns.jsonl")
        seen_samples = set()
        for attempt in read_log("attempts.jsonl"):
            i=attempt["index"]; turn=turns[i-1] if i<=len(turns) else {}
            packet=json.loads((case/f"prompt-{i:03d}.json").read_text())
            fresh=packet["latest_observation"].get("sensors",{})
            delivered = exposure(packet, seen_samples)
            history = delivered["history_raw_times_s"]
            result=turn.get("result",{}); usage=turn.get("usage") or {}; action=turn.get("action") or {}
            sampling=result.get("sampling",{});heat=result.get("sensors",{}).get("thermal",{})
            calls.append(dict(case=case.name,seed=entry["seed"],arm=entry["condition"],call=i,
                task=spec["task"],outcome=turn.get("failure") or ("returned" if turn else "in_flight"),
                action=action.get("skill",""),action_json=json.dumps(action,separators=(",",":")) if action else "",
                execution_error=result.get("error",""),fresh=" ".join(fresh),retained=" ".join(sorted(history)),
                **{key:json.dumps(value,separators=(",",":")) for key,value in delivered.items()},
                fresh_times_s=json.dumps({k:v["t_s"] for k,v in fresh.items()},separators=(",",":")),
                **latest_coverage(fresh,attempt["image_files"],case),
                attached_images=len(attempt["image_files"]),returned_channels=" ".join(result.get("sensors",{})),
                local_heat_checks=sampling.get("frames_checked"),trigger_reason=sampling.get("reason"),
                observed_roi_C=heat.get("cup_surface_roi_median_C"),submitted_utc=attempt.get("submitted_utc"),
                finished_utc=turn.get("finished_utc"),response_wall_s=turn.get("wall_s"),
                sim_before_s=turn.get("simulation_before_s"),sim_after_s=turn.get("simulation_after_s"),
                http_codes=" ".join(turn.get("transport_status_codes",[])),input=usage.get("input_tokens"),
                output=usage.get("output_tokens"),cache_read=usage.get("cached_input_tokens"),
                cache_write=usage.get("cache_write_input_tokens"),reasoning=usage.get("reasoning_output_tokens"),
                usd=per_call(usage),prompt_sha256=attempt["prompt_sha256"]))
        row=episode(case,entry)
        if row:endpoints.append(row)
    write_csv(out/"transport-calls.csv",calls);write_csv(out/"transport-episodes.csv",endpoints)
    shutil.copyfile(source/"manifest.json",out/"transport-plan.json")
    matched=contrast(plan,endpoints);write_json(out/"paired-results.json",matched)
    received=[r for r in calls if r["usd"] is not None]
    info=dict(task=spec["task"],snapshot_utc=timestamp,planned=len(plan),registered=len(spec["plan"]),started=started,terminal=len(endpoints),
              pairs=matched["terminal_pairs"],attempted=len(calls),received=len(received),pending=sum(r["outcome"]=="in_flight" for r in calls),
              confirmed_equivalent_usd=float(sum(r["usd"] for r in received)),input_tokens=sum(r["input"] for r in received),
              output_tokens=sum(r["output"] for r in received),conditions={},matched=matched)
    info["wait_ledger"] = [
        {key:r[key] for key in ("case","call","action","outcome","response_wall_s","sim_before_s","sim_after_s",
                                "submitted_utc","finished_utc","input","output","execution_error")}
        for r in calls
    ]
    for arm in ("A","C"):
        rows=[r for r in endpoints if r["condition"]==arm]
        prices=[r["estimated_usd"] for r in rows if r["estimated_usd"] is not None]
        wins=sum(r["outcome"]=="success" for r in rows)
        info["conditions"][arm]=dict(terminal=len(rows),wins=wins,complete_prices=len(prices),
            mean_usd=sum(prices)/len(rows) if rows and len(prices)==len(rows) else None,
            usd_per_success=sum(prices)/wins if wins and len(prices)==len(rows) else None,
            infra=sum(r["outcome"]=="infrastructure_error" for r in rows),end_reasons=dict(Counter(r["reason"] for r in rows)))
    write_json(out/"transport-snapshot.json",info)
    return info


def snapshot(runs, output):
    output.mkdir(parents=True, exist_ok=True)
    stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")
    bundle={}
    with tempfile.TemporaryDirectory() as tmp:
        for task,label in TASKS.items():
            out=output/"agents"/task
            out.mkdir(parents=True,exist_ok=True);zip_path=out/"evidence.zip"
            subprocess.run([sys.executable,str(ROOT/"tools/archive_astra_evidence.py"),str(runs/task),str(zip_path)],check=True)
            source=Path(tmp)/task
            with zipfile.ZipFile(zip_path) as z:z.extractall(source)
            plan = active_plan(runs/task, json.loads((source/"manifest.json").read_text()))
            bundle[label]=collect(source,out,stamp,plan)
    write_json(output/"agent-study.json",bundle)
    print(json.dumps({k:(v["terminal"],v["received"],v["attempted"]) for k,v in bundle.items()}),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=ROOT/"runs/wait-study")
    parser.add_argument("--out", type=Path, default=ROOT/"experiments/2026-12-02/data")
    parser.add_argument("--watch", action="store_true", help="Save a new snapshot after each terminal episode")
    parser.add_argument("--public-summary", type=Path, help="Also replace the static site's summary atomically")
    args = parser.parse_args()
    previous = None
    assigned = {(task, f"{row['seed']}-{row['condition']}") for task in TASKS
                for row in active_plan(args.runs/task, json.loads((args.runs/task/"manifest.json").read_text()))}
    while True:
        closed = {item for item in assigned if (args.runs/item[0]/item[1]/"result.json").is_file()}
        if closed != previous:
            try:
                snapshot(args.runs, args.out)
                if args.public_summary:
                    args.public_summary.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=args.public_summary.parent, delete=False) as tmp:
                        tmp.write((args.out/"agent-study.json").read_bytes())
                    Path(tmp.name).replace(args.public_summary)
                previous = closed
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                if not args.watch:
                    raise
                print(f"Snapshot not published. Retaining the previous public copy; will retry: {error}", file=sys.stderr, flush=True)
        if not args.watch or previous == assigned:
            return
        time.sleep(30)


if __name__=="__main__":
    main()
