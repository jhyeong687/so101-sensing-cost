"""Check time-selected observations against a complete sensor trace without model calls."""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from lab_tasks import PULSE_PROFILES
from pilot_console import Bench, CHANNELS
from run_astra_study import ThermalKey
from skillbook import Skillbook


@contextmanager
def fixture(profile, condition, mode="event", select_heat_detail=False):
    key = ThermalKey(2026120260, profile)
    with tempfile.TemporaryDirectory() as folder:
        bench = Bench(key, Path(folder), task=key.task, thermal_profile=profile)
        try:
            book = Skillbook(bench, condition, key.task, mode, select_heat_detail)
            greeting = book.greeting()
            assert profile not in json.dumps(greeting)
            yield book
        finally:
            bench.camera.close()


def dip_and_raise(book):
    def move(x, y, z, tilt):
        book.step({"skill": "move", "xyz_m": [x, y, z], "tilt_deg": tilt})
    move(.190, .046, .025, -4)
    book.step({"skill": "set_grip", "gap_mm": 15})
    move(.190, .046, .062, -11)
    move(.204, -.029, .063, -13)
    move(.204, -.029, .021, -4)
    for _ in range(3):
        book.step({"skill": "feel_contact"})
    move(.204, -.029, .063, -13)


def signature(packet):
    sample = packet["sensors"]["thermal"]
    return sample["t_s"], sample["cup_surface_roi_median_C"], hashlib.sha256(Path(sample["image"]).read_bytes()).hexdigest()


def check(profile):
    with fixture(profile, "C", "timer") as book:
        measurements = [signature(book.step({"skill": "sense_heat"})) for _ in range(48)]
        assert [t for t, _, _ in measurements] == [i / 4 for i in range(1, 49)]
        expected = next((entry for entry in measurements[1:] if entry[1] >= 34), measurements[-1])
        crossed = expected[1] >= 34
        assert crossed == profile.endswith("hot")
        assert measurements[-1][1] < 34
        assert book.step({"skill": "finish"})["success"] == (not crossed)

    for condition in ("C", "A"):
        with fixture(profile, condition) as book:
            packet = book.step({"skill": "sense_heat", "at_s": 12, "roi_at_least_C": 34})
            assert signature(packet) == expected
            assert set(packet["sensors"]) == (set(CHANNELS) if condition == "A" else {"thermal"})
            assert packet["sampling"]["reason"] == ("roi_threshold" if crossed else "deadline")
            assert packet["sampling"]["frames_checked"] == round((expected[0] - .25) * 4)
            if crossed:
                dip_and_raise(book)
            assert book.step({"skill": "finish"})["success"]
    with fixture(profile, "C", "timer") as book:
        for req in ({"at_s": 0}, {"at_s": .37}, {"at_s": 12.25}, {"at_s": 2, "roi_at_least_C": 34}):
            before = book.bench.steps
            try:
                book.step({"skill": "sense_heat", **req})
            except ValueError:
                assert book.bench.steps == before
            else:
                raise AssertionError(f"Unexpected valid request {req}")
        assert not book.step({"skill": "finish"})["success"]
        final = book.step({"skill": "sense_heat", "at_s": 12})
        assert signature(final) == measurements[-1] and final["sampling"]["reason"] == "scheduled_time"
        if not crossed:
            dip_and_raise(book)
            assert not book.step({"skill": "finish"})["success"]
    with fixture(profile, "C", select_heat_detail=True) as book:
        packet = book.step({"skill": "sense_heat", "at_s": 12, "roi_at_least_C": 34, "detail": "cup_roi"})
        heat = packet["sensors"]["thermal"]
        assert heat["t_s"] == expected[0] and heat["cup_surface_roi_median_C"] == expected[1]
        assert heat["parent_size_px"] == [32, 24] and heat["crop_origin_xy_px"] == [14, 10]
        path = Path(heat["image"])
        with Image.open(path) as small, Image.open(path.with_stem(path.stem.removesuffix("-crop"))) as full:
            assert small.size == (4, 4) and small.tobytes() == full.crop((14, 10, 18, 14)).tobytes()
    return {"profile": profile, "trace": [[t, c] for t, c, _ in measurements],
            "event_t_s": expected[0], "event_roi_C": expected[1], "event_detected": crossed,
            "endpoint_roi_C": measurements[-1][1]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    rows = [check(profile) for profile in PULSE_PROFILES]
    report = {"source": "MuJoCo instrument check with scripted manipulation", "model_calls": 0,
              "seed": 2026120260, "threshold_C": 34, "profiles": rows}
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    for row in rows:
        print(row["profile"], row["event_t_s"], row["event_roi_C"], row["endpoint_roi_C"])


if __name__ == "__main__":
    main()
