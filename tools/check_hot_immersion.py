"""Independent development task: first wet contact must occur while the surface is at least 34 C."""
import argparse
import json
from pathlib import Path
import tempfile

from run_astra_study import Bench, Skillbook, ThermalKey
from lab_tasks import PULSE_PROFILES, THRESHOLD_C, WINDOW_S


def move(book, x, y, z, tilt):
    book.step({"skill": "move", "xyz_m": [x, y, z], "tilt_deg": tilt})


def pick(book):
    move(book, .190, .046, .025, -4)
    book.step({"skill": "set_grip", "gap_mm": 15})
    move(book, .190, .046, .062, -11)


def evaluate(seed, profile, preposition, delay):
    with tempfile.TemporaryDirectory() as folder:
        key = ThermalKey(seed, profile)
        bench = Bench(key, Path(folder), task=key.task, thermal_profile=profile)
        try:
            book = Skillbook(bench, "C", key.task, "event")
            book.greeting()
            if preposition:
                pick(book)
                # Wait beside the cup to leave the fixed overhead thermal camera a clear line of sight.
                move(book, .174, -.057, .063, -13)
            request_s = bench.steps / bench.hz
            returned = book.step({"skill": "sense_heat", "roi_at_least_C": THRESHOLD_C, "at_s": WINDOW_S})
            sample = returned["sensors"]["thermal"]
            hit = returned["sampling"]["reason"] == "roi_threshold"
            elapsed = bench.steps / bench.hz
            expired = hit and elapsed + delay > WINDOW_S
            if hit:
                bench.advance(round(min(delay, WINDOW_S-elapsed) * bench.hz))
                if not expired:
                    if not preposition:
                        pick(book)
                    move(book, .204, -.029, .063, -13)
                    move(book, .204, -.029, .021, -4)
                    for _ in range(3):
                        book.step({"skill": "feel_contact"})
                    move(book, .204, -.029, .063, -13)
            outcome = book.step({"skill": "finish"})
            lab = bench.lab
            wet = lab.first_wet_s
            first_C = lab.celsius(wet) if wet is not None else None
            above = first_C is not None and first_C >= THRESHOLD_C and wet <= WINDOW_S
            return dict(seed=seed, profile=profile, preposition=preposition, delay_s=delay,
                        request_s=request_s, returned_s=sample["t_s"], apparent_C=sample["cup_surface_roi_median_C"],
                        returned_reason=returned["sampling"]["reason"], local_frames_checked=returned["sampling"]["frames_checked"],
                        expired=expired, true_crossing_s=lab.first_crossing_s, first_wet_s=wet,
                        true_surface_C_at_entry=first_C, longest_dip_s=lab.longest_dip_s, episode_end_s=bench.data.time,
                        original_event_success=outcome["success"], original_reason=outcome["reason"],
                        hot_entry_success=bool(outcome["success"] and (lab.first_crossing_s is None or above)))
        finally:
            bench.camera.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with args.out.open("x") as output:
        for i, profile in enumerate(PULSE_PROFILES):
            for j in range(2):
                for preposition in (False, True):
                    for delay in (0., 2., 16.65):
                        row = evaluate(2026142000+2*i+j, profile, preposition, delay)
                        output.write(json.dumps(row, allow_nan=False)+"\n")
                        output.flush()
            print(profile, flush=True)


if __name__ == "__main__":
    main()
