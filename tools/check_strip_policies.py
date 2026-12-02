"""Closed-loop fixed-controller strip trials on independently reset simulated scenes."""
import argparse
import csv
from pathlib import Path
import tempfile
from unittest.mock import patch

from check_timed_sensing import dip_and_raise
from run_astra_study import Bench, Skillbook, ThermalKey
import pilot_console
from lab_tasks import PULSE_PROFILES, WINDOW_S, THRESHOLD_C


def trial(seed, profile, offset, policy):
    builder = pilot_console.lab_scene
    def shifted(*args):
        model, data, lab = builder(*args)
        lab.center_s += offset
        return model, data, lab
    with tempfile.TemporaryDirectory() as tmp, patch.object(pilot_console, "lab_scene", shifted):
        key = ThermalKey(seed, profile)
        bench = Bench(key, Path(tmp), task=key.task, thermal_profile=profile)
        try:
            book = Skillbook(bench, "C", key.task, "event")
            book.greeting()
            if policy == "stream":
                requests = [{} for _ in range(48)]
            elif policy == "fixed_two":
                requests = [{"at_s": t} for t in (3.5, 8.5)]
            elif policy == "endpoint":
                requests = [{"at_s": WINDOW_S}]
            else:
                requests = [{"at_s": WINDOW_S, "roi_at_least_C": THRESHOLD_C}]
            observed = []
            decision = False
            checks = 0
            for timing in requests:
                packet = book.step({"skill": "sense_heat", **timing})
                ir = packet["sensors"]["thermal"]
                observed.append((ir["t_s"],ir["cup_surface_roi_median_C"]))
                checks += packet.get("sampling",{}).get("frames_checked",0)
                if observed[-1][1] >= THRESHOLD_C:
                    decision = True
                    break
            if decision:
                dip_and_raise(book)
            else:
                # A dry strip stays put until the deadline, with no further transmissions.
                bench.advance(max(0,round((WINDOW_S - bench.data.time)*bench.hz)))
            finish = book.step({"skill": "finish"})
            lab = bench.lab
            return dict(seed=seed,profile=profile,shift_s=offset,policy=policy,
                        forwarded_decision_frames=len(observed),local_scheduled_frames_checked=checks,
                        decision_dip=int(decision),last_observed_s=observed[-1][0],last_apparent_C=observed[-1][1],
                        first_physical_crossing_s=lab.first_crossing_s,first_wet_s=lab.first_wet_s,
                        longest_continuous_immersion_s=lab.longest_dip_s,finish_s=round(bench.data.time,4),
                        success=int(finish["success"]),reason=finish["reason"])
        finally:
            bench.camera.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",required=True,type=Path)
    args=p.parse_args()
    with args.out.open("x",newline="") as out:
        writer=None
        for i,profile in enumerate(PULSE_PROFILES):
            for j in range(6):
                seed=2026123100+6*i+j
                for offset in (0., -1.5 if j%2==0 else 1.5):
                    for policy in ("stream","endpoint","fixed_two","local_trigger"):
                        r=trial(seed,profile,offset,policy)
                        if writer is None:
                            writer=csv.DictWriter(out,fieldnames=list(r))
                            writer.writeheader()
                        writer.writerow(r)
                        out.flush()
            print(profile,flush=True)


if __name__=="__main__":
    main()
