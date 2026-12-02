"""Paired trace replay of thermal acquisition schedules, without calls to a language model."""
import argparse
import csv
from pathlib import Path
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from lab_tasks import PULSE_PROFILES, WINDOW_S, THRESHOLD_C
from pilot_console import Bench
from run_astra_study import ThermalKey


def collect(profile, seed, offset):
    with tempfile.TemporaryDirectory() as temp:
        return collect_at_pose(profile, seed, offset, Path(temp))


def collect_at_pose(profile, seed, offset, folder):
    # Set the pulse center before the camera captures its first subpage.
    from unittest.mock import patch
    from pilot_console import lab_scene
    def shifted_scene(*args):
        model, data, lab = lab_scene(*args)
        lab.center_s += offset
        return model, data, lab
    with patch("pilot_console.lab_scene", shifted_scene):
        bench = Bench(ThermalKey(seed, profile), folder, task="thermal_window", thermal_profile=profile)
    try:
        return read_trace(bench, seed, profile, offset)
    finally:
        bench.camera.close()


def read_trace(bench, seed, profile, offset):
    lab = bench.lab
    readings = []
    for i in range(1, 1+int(WINDOW_S*4)):
        if i > 1:
            bench.advance(bench.hz // 4)
        t = round(bench.thermal_t, 4)
        assert t == i / 4
        readings.append(dict(seed=seed, profile=profile, offset_s=offset, t_s=t,
            apparent_roi_C=lab.estimate(bench.last_thermal), surface_C=round(lab.celsius(t), 5)))
    truth = int(lab.first_crossing_s is not None)
    measured = np.array([r["apparent_roi_C"] for r in readings])
    above = np.flatnonzero(measured >= THRESHOLD_C)
    schedules = []
    for name, indices in (("full",range(48)), ("endpoint",[47]), ("fixed_two",[13,33]),
                            ("local_event",[int(above[0]) if len(above) else 47])):
        indices = list(indices)
        hit = next((j for j in indices if measured[j] >= THRESHOLD_C), None)
        schedules.append(dict(seed=seed,profile=profile,offset_s=offset,policy=name,truth=truth,
            detected=int(hit is not None),correct=int(truth==(hit is not None)),
            sent_frames=len(indices),local_roi_checks=(indices[-1]+1 if name=="local_event" else 0),
            detection_s=(hit+1)/4 if hit is not None else "",
            first_true_crossing_s=round(lab.first_crossing_s,4) if truth else ""))
    return readings, schedules


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    streams=[]
    try:
        for name in ("thermal-traces.csv","thermal-policies.csv"):
            streams.append((args.out/name).open("x",newline=""))
        writers=[]
        for k,profile in enumerate(PULSE_PROFILES):
            for j in range(12):
                seed=2026121000+k*12+j
                for offset in (0., -1.5 if j%2==0 else 1.5):
                    results=collect(profile,seed,offset)
                    if not writers:
                        writers=[csv.DictWriter(f, fieldnames=list(block[0])) for f,block in zip(streams,results)]
                        for writer in writers:
                            writer.writeheader()
                    for f,writer,block in zip(streams,writers,results):
                        writer.writerows(block)
                        f.flush()
            print(profile,flush=True)
    finally:
        for stream in streams:
            stream.close()


if __name__=="__main__":
    main()
