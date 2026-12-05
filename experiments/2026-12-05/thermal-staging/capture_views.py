"""Same physical time at three stationary staging poses on an independent diagnostic scene."""
import json
import tempfile
from pathlib import Path

import numpy as np

from run_staging import HERE, Bench, Skillbook, ThermalKey, POSES, prepare, measure
from preview_rig import render_view
from sensors import visual_options
from bench_capture import THERMAL_RAMP, colorize
from PIL import Image


def main():
    out = HERE / "geometry"
    out.mkdir(exist_ok=True)
    scale = np.linspace(18.,38.,201)[None, :]
    Image.fromarray(colorize(scale,[18.,38.],THERMAL_RAMP)).save(out/"thermal-scale.png")
    diagnostics = []
    for name in POSES:
        with tempfile.TemporaryDirectory() as tmp:
            key = ThermalKey(2026165102, "late_hot")
            bench = Bench(key, Path(tmp), task=key.task, thermal_profile=key.thermal_profile)
            try:
                book = Skillbook(bench, "C", key.task, "event")
                prepare(bench, book, name)
                bench.advance(round(8.5 * bench.hz) - bench.steps)
                view = render_view(bench.camera.rgb, bench.data, visual_options(),
                                   np.array([.29,-.295,.16]), [.20,-.015,.037], [0,0,1], .23)
                view.save(out/f"{name}-rgb.png")
                pixels = colorize(bench.last_thermal,[18.,38.],THERMAL_RAMP)
                Image.fromarray(pixels).save(out/f"{name}-ir.png")
                diagnostics.append({"position":name,"seed":key.seed,"t_s":8.5,"apparent_C":bench.lab.estimate(bench.last_thermal),
                                    "model_surface_C":float(bench.lab.celsius(bench.data.time)),
                                    "camera_frame_s":round(bench.thermal_t,6),**measure(bench)})
            finally:
                bench.camera.close()
    (out/"views.json").write_text(json.dumps(diagnostics,indent=2)+"\n")


if __name__ == "__main__":
    main()
