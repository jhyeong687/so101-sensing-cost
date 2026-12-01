"""Researcher-only contact tests using surveyed fixture poses, with synchronized sensor captures."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import mujoco as mj
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import THERMAL_RAMP, THERMAL_SCALE, colorize, write_pcm24
from pilot import EpisodeKey
from pilot_console import Bench
from preview_rig import render_view
from sensors import AUDIO_HZ, read_taxels, visual_options


def dbfs(values):
    return round(20 * np.log10(max(float(np.sqrt(np.mean(values.astype(float) ** 2))), 1.e-8)), 2)


def perform_grip(bench, xy, gap, start):
    for z, tilt in ((.078, -15.), (.025, -10.)):
        bench.execute({"op":"act", "xyz_m":[*xy, z], "tilt_deg":tilt})
    bench.execute({"op":"act", "gap_mm":gap})
    bench.advance(250)
    bench.execute({"op":"act", "gap_mm":62.})
    bench.advance(125 - (bench.steps - start) % 125)


def capture(out, trial_id, label, specimen, gap):
    trial_dir = out / trial_id
    trial_dir.mkdir(parents=True, exist_ok=True)
    base = f"media/materials/{trial_id}/"
    with tempfile.TemporaryDirectory() as tmp:
        bench = Bench(EpisodeKey(2026120101, "thermal_only", "open", specimen), Path(tmp))
        model, data = bench.model, bench.data
        start = bench.steps
        slot = bench.mission.warm_index - 1
        xy = data.geom(f"wall_{slot+1}").xpos[:2].copy()
        opt = visual_options()
        pictures, rows, pcm, taxels, degrees = [], [], [], [], []
        audio_block = np.empty((5, bench.mic.count), np.float32)
        try:
            with mj.Renderer(model, width=640, height=360) as camera:
                def read_sample(t, block):
                    forces = read_taxels(model, data)
                    shell = bench.shell.telemetry(data) if specimen == "can" else None
                    row = {"t": round(t, 4),
                           "pad_N": forces[:, :, 2].sum(axis=1).round(4).tolist(),
                           "dent_mm": round(float(shell["indent_mm"][slot]), 4) if shell else None,
                           "residual_mm": round(float(shell["residual_mm"][slot]), 4) if shell else None,
                           "plastic_rise_mK": round(float(shell["temperature_rise_mK"][slot]), 6) if shell else None,
                           "plastic_heat_mJ": round(float(shell["plastic_heat_mJ"][slot]), 6) if shell else None,
                           "audio_rms_dbfs": dbfs(block)}
                    if shell:
                        row["events"] = shell["events"][slot]
                        if "sectors_mm" in shell:
                            row["sectors_mm"] = np.asarray(shell["sectors_mm"][slot]).round(4).tolist()
                    taxels.append(forces.astype(np.float32))
                    rows.append(row)
                    return row

                def photograph(row):
                    n = len(pictures)
                    rgb_name = f"{n:03d}-rgb.webp"
                    heat_name = f"{n:03d}-thermal.png"
                    rgb = render_view(camera, data, opt, np.array([.51,-.315,.213]),
                                      [.205,.022,.041], [0.,0.,1.], .235)
                    rgb.save(trial_dir / rgb_name, quality=88)
                    heat = bench.last_thermal
                    Image.fromarray(colorize(heat, THERMAL_SCALE, THERMAL_RAMP)).save(trial_dir / heat_name)
                    pictures.append(dict(row, rgb=base+rgb_name, thermal=base+heat_name,
                                         thermal_t_s=round(bench.thermal_t - start/bench.hz, 4),
                                         thermal_range_C=[round(float(heat.min()), 2), round(float(heat.max()), 2)]))
                    degrees.append(heat.copy())

                photograph(read_sample(0., bench.ring[-5:]))
                advance = bench.advance
                def record_advance(count):
                    for _ in range(count):
                        advance(1)
                        tick = bench.steps - start
                        block = bench.ring[(bench.steps-1) % len(bench.ring)].copy()
                        pcm.append(block)
                        audio_block[(tick-1) % 5] = block
                        if tick % 5 == 0:
                            row = read_sample(tick / bench.hz, audio_block)
                            if tick % 125 == 0:
                                photograph(row)
                bench.advance = record_advance
                perform_grip(bench, xy, gap, start)
        finally:
            bench.camera.close()
    audio = np.concatenate(pcm)
    write_pcm24(trial_dir / "microphone.wav", audio)
    np.savez_compressed(trial_dir / "sensors.npz", tactile_t_s=[row["t"] for row in rows],
                        taxels_xyz_N=taxels, thermal_t_s=[row["thermal_t_s"] for row in pictures],
                        thermal_C=degrees, audio_Hz=AUDIO_HZ)
    return {"id":trial_id, "label":label, "sample":specimen, "source":"MuJoCo commissioning; simulated audio",
            "seed":2026120101, "requested_gap_mm":gap, "frames":pictures, "series":rows, "wav":base+"microphone.wav",
            "raw":base+"sensors.npz", "sample_rate_Hz":AUDIO_HZ, "tactile_Hz":100,
            "duration_s":round(len(audio)/AUDIO_HZ, 5),
            "waveform":[round(float(abs(block).max()), 5) for block in np.array_split(audio, 600)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT/"docs/media/materials")
    parser.add_argument("--gentle-gap", type=float, default=26.)
    parser.add_argument("--strong-gap", type=float, default=21.)
    args = parser.parse_args()
    trials = [capture(args.out, "can-gentle", "얇은 캔 · 약한 그립", "can", args.gentle_gap),
              capture(args.out, "can-strong", "얇은 캔 · 강한 그립", "can", args.strong_gap),
              capture(args.out, "water-vial", "물 시료병", "vial", 18.)]
    for trial in trials:
        print(trial["id"], "touch", np.max([r["pad_N"] for r in trial["series"]], axis=0),
              "residual", trial["series"][-1]["residual_mm"],
              "snap events", trial["series"][-1].get("events"))
    (args.out / "index.json").write_text(json.dumps({"trials":trials},
        ensure_ascii=False, separators=(",", ":"), allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
