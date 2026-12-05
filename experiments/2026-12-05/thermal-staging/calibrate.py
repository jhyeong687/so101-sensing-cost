"""Development-only bench sweep of clearance and visibility, isolated from the evaluation seeds."""
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from check_hot_immersion import Bench, Skillbook, ThermalKey, move, pick
from lab_tasks import THERMAL_ROI
import numpy as np


def measure(bench):
    tip = bench.data.site("paper_tip").xpos
    pool = bench.data.site("water_surface").xpos
    delta = (tip - pool) * 1000
    return {"clearance_mm": round(float(delta[2]), 3),
            "horizontal_offset_mm": round(float(np.linalg.norm(delta[:2])), 3),
            "roi_visible_ray_fraction": round(float(bench.heat.surface_visibility[THERMAL_ROI].mean()), 5)}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        seed = 2026165100
        key = ThermalKey(seed, "late_near")
        bench = Bench(key, Path(tmp), task=key.task, thermal_profile=key.thermal_profile)
        try:
            book = Skillbook(bench, "C", key.task, "event")
            book.greeting()
            pick(book)
            poses = [(0.204, -0.029, .063, -13), (.204, -.029, .040, -4),
                     (.204, -.029, .036, -4), (.204, -.029, .034, -4),
                     (.190, -.044, .036, -4), (.185, -.046, .036, -4),
                     (.181, -.049, .040, -4), (.174, -.057, .063, -13)]
            for dx, dy in ((0, 20), (0, -20), (20, 0), (-20, 0),
                           (0, 29), (0, -29), (29, 0), (-29, 0),
                           (-18, 18), (18, 18), (18, -18), (-18, -18)):
                poses.append((round(.204 + dx/1000, 3), round(-.029 + dy/1000, 3), .036, -4))
            output = []
            for pose in poses:
                move(book, *pose)
                bench.advance(bench.hz//2)
                output.append({"tcp_xyzt": pose, **measure(bench), "ever_wet": bench.lab.first_wet_s is not None})
            (HERE/"clearance-development.json").write_text(json.dumps({"seed":seed,"profile":"late_near","positions":output},
                                                                    indent=2)+"\n")
            print(json.dumps(output))
        finally:
            bench.camera.close()
