"""Render one preselected paired scene at 25 fps from the same physics and sensor clocks."""
import csv
from functools import lru_cache
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from run import HERE, evaluate, assignment
from bench_capture import THERMAL_RAMP, colorize
from preview_rig import render_view
from sensors import read_taxels, visual_options

FPS = 25
PANEL = 400
HEIGHT = 410
LABELS = {"local_trigger": "On-board trigger", "remote_latched": "2 s delayed command",
          "remote_recheck": "2 s delay + recheck"}
ACCENTS = {"local_trigger": "#b9ed75", "remote_latched": "#ffb276", "remote_recheck": "#86d5f3"}
SEED = 2026161200  # first replicate of the preassigned late/heated stratum


@lru_cache(maxsize=8)
def font(size, bold=False):
    for name in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
                 ("/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else
                  "/System/Library/Fonts/Supplemental/Arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


class Recorder:
    def __init__(self, destination):
        self.destination = destination
        destination.mkdir()
        self.rows = []

    def attach(self, bench):
        original_advance = bench.advance
        period = bench.hz // FPS
        start = bench.steps
        options = visual_options()

        def sample():
            sec = bench.steps / bench.hz
            lab = bench.lab
            frame = render_view(bench.camera.rgb, bench.data, options, np.array([.29, -.295, .163]),
                                [.202, .013, .047], [0, 0, 1], .28).resize((PANEL, 225), Image.Resampling.LANCZOS)
            heat = Image.fromarray(colorize(bench.last_thermal, [18., 38.], THERMAL_RAMP))
            heat = heat.resize((96, 72), Image.Resampling.NEAREST)
            pix = ImageDraw.Draw(heat)
            pix.rectangle((42, 30, 53, 41), outline="white", width=1)
            frame.paste(heat, (PANEL - 102, 6))
            i = len(self.rows)
            frame.save(self.destination / f"{i:04}.jpg", quality=91)
            normal = read_taxels(bench.model, bench.data)[:, :, 2].sum(axis=1)
            self.rows.append({"sim_s": sec, "thermal_frame_s": round(bench.thermal_t, 6),
                              "apparent_C": lab.estimate(bench.last_thermal), "surface_C": round(float(lab.celsius(sec)), 4),
                              "tip_depth_mm": round(float(lab.depth_mm), 4), "first_wet_s": lab.first_wet_s,
                              "left_pad_Fz_N": round(float(normal[0]), 4), "right_pad_Fz_N": round(float(normal[1]), 4)})

        def record(steps):
            while steps:
                chunk = min(steps, period - (bench.steps-start) % period)
                original_advance(chunk)
                steps -= chunk
                if (bench.steps - start) % period == 0:
                    sample()

        sample()
        bench.advance = record


def phase(t, r):
    if t < r["ready_s"]:
        return "Preparing the strip"
    if t < r["event_or_deadline_sample_s"]:
        return "Waiting for a 34 °C reading"
    if t < r["response_due_s"]:
        return "Waiting for command"
    if r["controller_action"] == "fresh_guard_veto":
        return f"Dip vetoed at {r['recheck_C']:.2f} °C"
    if r["first_wet_s"] is None or t < r["first_wet_s"]:
        return "Moving toward the cup"
    return f"First wet contact   {r['entry_C']:.1f} °C"


def main():
    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    archive = [json.loads(s) for s in (destination / "trials.jsonl").read_text().splitlines()]
    specifications = [("local_trigger", 0.), ("remote_latched", 2.), ("remote_recheck", 2.)]
    captures = []
    trace = []
    with tempfile.TemporaryDirectory() as tmp:
        for policy, delay in specifications:
            r = next(r for r in assignment() if (r["seed"], r["policy"], r["injected_delay_s"]) == (SEED, policy, delay))
            rec = Recorder(Path(tmp) / policy)
            repeated = evaluate(r, rec)
            row = next(s for s in archive if s["id"] == r["id"])
            assert repeated == row, "Media replay diverged from the recorded experimental result"
            captures.append((rec, row))
            trace.extend({"policy": policy, **s} for s in rec.rows)
        with (destination / "replay-samples.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=trace[0], lineterminator="\n")
            w.writeheader()
            w.writerows(trace)
        video = destination / "paired-hot-entry.mp4"
        cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
               f"{3*PANEL}x{HEIGHT}", "-r", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264",
               "-threads", "2", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            poster_at = round((captures[1][1]["first_wet_s"] - .25) * FPS) + 2
            maximum = max(len(rec.rows) for rec, _ in captures)
            for i in range(maximum):
                canvas = Image.new("RGB", (3 * PANEL, HEIGHT), "#111b1a")
                draw = ImageDraw.Draw(canvas)
                draw.text((12, 7), "Can a 34 °C reading survive the delay before wet contact?",
                          font=font(22, True), fill="#ecf5ee")
                draw.text((12, 36), "SO-ARM101  /  MuJoCo     •     Matched scene and dip trajectory",
                          font=font(15), fill="#b4c6be")
                t = .25 + i / FPS
                draw.text((3*PANEL-154, 12), f"Sim   {t:5.2f} s", font=font(18), fill="#e6f0e5")
                for col, (rec, r) in enumerate(captures):
                    x = col * PANEL
                    color = ACCENTS[r["policy"]]
                    slot = min(i, len(rec.rows)-1)
                    s = rec.rows[slot]
                    draw.rectangle((x+1, 63, x+PANEL-2, 65), fill=color)
                    draw.text((x+9, 73), LABELS[r["policy"]], font=font(19, True), fill=color)
                    with Image.open(rec.destination / f"{slot:04}.jpg") as panel:
                        canvas.paste(panel, (x, 101))
                    if i >= len(rec.rows):
                        status = f"Wet at {r['entry_C']:.1f} °C" if r["first_wet_s"] is not None else "Strip dry"
                        caption = f"{status}   ·   End {r['end_s']:.2f} s"
                    else:
                        caption = phase(s["sim_s"], r)
                    draw.text((x+9, 332), caption, font=font(17, True), fill="#ecf5ee")
                    draw.text((x+9, 358), f"IR  {s['apparent_C']:.1f} °C    at  {s['thermal_frame_s']:.2f} s",
                              font=font(15), fill="#b4c6be")
                    draw.text((x+9, 381), f"Evaluator surface   {s['surface_C']:.1f} °C",
                              font=font(15), fill="#b4c6be")
                proc.stdin.write(canvas.tobytes())
                if i == poster_at:
                    canvas.save(destination / "paired-hot-entry.jpg", quality=93)
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("Video encoder failed")
    print(video)


if __name__ == "__main__":
    main()
