"""Time the production simulator packet path at two fixed poses of one archived can."""
import hashlib
import json
import platform
import random
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from unittest.mock import patch

import numpy as np
from PIL import Image

from measure import HERE, GROUPS, write_csv

ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent/"subscription-study"))
from analyze import CURRENT, lines, registration
from recover_at_rejection import physical_signature
from run_registered_astra import episode_key
from run_astra_study import Bench, Skillbook, prompt_payload
from sensors import read_taxels

REPS = 12


def measure_pose(bench, pose):
    rng = random.Random(202612052)
    variants = {"empty":[], **GROUPS, "all":[ch for values in GROUPS.values() for ch in values]}
    before = physical_signature(bench)
    capture = bench.camera.read
    save_png = Image.Image.save
    rows = []
    for repeat in range(REPS+1):
        order=list(variants)
        rng.shuffle(order)
        for group in order:
            chunks = {"camera_read_ns":0, "png_save_ns":0}
            def read(*args, **kwargs):
                start=perf_counter_ns()
                result=capture(*args,**kwargs)
                chunks["camera_read_ns"]+=perf_counter_ns()-start
                return result

            def save(image,*args,**kwargs):
                start=perf_counter_ns()
                result=save_png(image,*args,**kwargs)
                chunks["png_save_ns"]+=perf_counter_ns()-start
                return result

            with patch.object(bench.camera,"read",read), patch.object(Image.Image,"save",save):
                start=perf_counter_ns()
                packet=bench.packet(variants[group])
                ready=perf_counter_ns()
                _, paths=prompt_payload({},[],{"sensors":packet},sparse_touch=True)
                finish=perf_counter_ns()
            if set(packet)!=set(variants[group]):
                raise ValueError("Changed channels")
            if repeat:
                rows.append(dict(pose=pose,group=group,repeat=repeat,sim_s=round(bench.data.time,6),
                    source_images=len(paths), packet_ms=(ready-start)/1e6,serialize_ms=(finish-ready)/1e6,
                    shared_camera_read_ms=chunks["camera_read_ns"]/1e6,
                    png_encode_and_write_ms=chunks["png_save_ns"]/1e6))
    if before!=physical_signature(bench):
        raise ValueError("Timing measurements changed the robot or sensor buffers")
    return rows


def main():
    entry=next(r for r in registration() if r["seed"]=="2026156000" and r["arm"]=="E")
    folder=CURRENT/"can_transfer/2026156000-E"
    turns=lines(folder/"turns.jsonl")
    with tempfile.TemporaryDirectory() as d:
        bench=Bench(episode_key(entry),Path(d))
        try:
            book=Skillbook(bench,"E",None,"event",False)
            book.greeting()
            rows=measure_pose(bench,"initial")
            for turn in turns:
                try:
                    book.step(turn["action"])
                except ValueError as error:
                    if str(error)!=turn["result"].get("error"):raise
                if abs(bench.data.time-turn["simulation_after_s"])>1e-6:raise ValueError("Clock mismatch")
                loads=np.maximum(0,read_taxels(bench.model,bench.data)[:,:,2]).sum(axis=1)
                if turn["action"].get("skill")=="set_grip" and min(loads)>.1:
                    rows.extend(measure_pose(bench,"first_loaded_grip"))
                    break
            else:raise ValueError("No loaded pose")
        finally:
            bench.camera.close()
    write_csv("local-packet-timing.csv",rows)
    summary=[]
    for pose,group in dict.fromkeys((r["pose"],r["group"]) for r in rows):
        matches=[r for r in rows if (r["pose"],r["group"])==(pose,group)]
        summary.append(dict(pose=pose,group=group,n=len(matches),**{k:median(r[k] for r in matches)
                     for k in ("packet_ms","serialize_ms","shared_camera_read_ms","png_encode_and_write_ms")}))
    write_csv("local-packet-medians.csv",summary)
    metadata=dict(benchmark="in-process simulated packet preparation; one host under concurrent study load",
        platform=platform.platform(),architecture=platform.machine(),python=platform.python_version(),
        source="can_transfer/2026156000-E",source_turns_sha256=hashlib.sha256((folder/"turns.jsonl").read_bytes()).hexdigest(),
        arms=list(GROUPS),excluded_warmup_per_pose_and_variant=1,randomized_blocks=REPS,
        timed_steps="Bench.packet; camera.read and PNG saves are components. Serialization uses sparse-touch prompt_payload.",
        excludes="time preceding a request to synthesize audio or expose the buffered thermal sample, remote inference, hardware latency",
        samples=len(rows))
    (HERE/"local-packet-provenance.json").write_text(json.dumps(metadata,indent=2)+"\n")
    print(len(rows),"timed requests. Loaded pose",round(min(loads),3),"N")
    print([(r["group"],round(r["packet_ms"],2)) for r in summary if r["pose"]=="initial"])


if __name__=="__main__":
    main()
