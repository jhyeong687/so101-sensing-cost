"""Compare fresh 8 Hz thermal frames with the 4 Hz recordings of the same scenes."""
import argparse
import csv
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from thermal_sampling_study import ROOT, ThermalKey, Bench
from lab_tasks import THRESHOLD_C, WINDOW_S, lab_scene


def run(seed, profile, offset):
    def shifted(*args):
        model, data, lab = lab_scene(*args)
        lab.center_s += offset
        return model, data, lab
    with tempfile.TemporaryDirectory() as folder, patch("pilot_console.SUBPAGE_HZ", 16), patch("pilot_console.lab_scene", shifted):
        bench = Bench(ThermalKey(seed, profile), Path(folder), task="thermal_window", thermal_profile=profile)
        try:
            trace = []
            for i in range(2, int(WINDOW_S*8)+1):
                target = int(i*bench.hz/8 + .5)
                bench.advance(target - bench.steps)
                assert abs(bench.thermal_t - i/8) <= .001001
                trace.append((round(bench.thermal_t,4),bench.lab.estimate(bench.last_thermal)))
            return trace, bench.lab.first_crossing_s
        finally:
            bench.camera.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path)
    args=parser.parse_args()
    with (args.data/"thermal-policies.csv").open() as f:
        cases=[r for r in csv.DictReader(f) if r["policy"]=="full"]
    assert len(cases)==96 and len({(r["seed"],r["offset_s"]) for r in cases})==96
    with (args.data/"thermal-8hz-traces.csv").open("x",newline="") as f, (args.data/"thermal-rates.csv").open("x",newline="") as g:
        writer=csv.writer(f); writer.writerow(["seed","profile","offset_s","t_s","apparent_roi_C"])
        result=csv.writer(g); result.writerow(["seed","profile","offset_s","crossing_s","detected_4hz_s","detected_8hz_s"])
        for r in cases:
            key=[int(r["seed"]),r["profile"],float(r["offset_s"])]
            trace, truth=run(*key)
            writer.writerows([*key,t,v] for t,v in trace)
            assert (truth is not None)==bool(int(r["truth"]))
            hit=next((t for t,v in trace if v>=THRESHOLD_C),"")
            result.writerow([*key,r["first_true_crossing_s"],r["detection_s"],hit])


if __name__=="__main__":
    main()
