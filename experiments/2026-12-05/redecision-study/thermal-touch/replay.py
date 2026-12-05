"""Aligned replay of the first registered narrow-tab, late-qualification scene."""
import csv
import json
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from run_compound import GATES, HERE, loads, run_trial
from preview_rig import render_view
from sensors import visual_options
from bench_capture import THERMAL_RAMP, colorize

FPS, PANEL, HEADER, HEIGHT = 25, 490, 65, 492
POLICIES = ("both", "no_history")
NAMES = ("Touch + thermal history", "Touch + latest temperature")


@lru_cache(maxsize=10)
def font(size):
    for name in ("DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


class Capture:
    def __init__(self, path):
        self.path = path
        self.rows = []

    def attach(self, bench):
        advance = bench.advance
        start = bench.steps
        interval = bench.hz//FPS
        options = visual_options()

        def sample():
            scene = render_view(bench.camera.rgb, bench.data, options, np.array([.29,-.295,.163]),
                                [.202,.013,.047], [0,0,1], .27).resize((PANEL,276),Image.Resampling.LANCZOS)
            ir = Image.fromarray(colorize(bench.last_thermal,[18,38],THERMAL_RAMP)).resize((112,84),Image.Resampling.NEAREST)
            scene.paste(ir,(PANEL-118,5))
            scene.save(self.path/f"{len(self.rows):04d}.jpg",quality=93)
            f = loads(bench)
            self.rows.append((bench.steps/bench.hz, round(bench.thermal_t,6), bench.lab.estimate(bench.last_thermal),
                              float(f[0]), float(f[1]), float(bench.lab.depth_mm)))

        def record(steps):
            while steps:
                delta=min(steps,interval-(bench.steps-start)%interval)
                advance(delta)
                steps-=delta
                if (bench.steps-start)%interval==0:
                    sample()

        sample()
        bench.advance=record


def main():
    ledger=[json.loads(x) for x in (HERE/"evaluation/trials.jsonl").read_text().splitlines()]
    with tempfile.TemporaryDirectory() as scratch:
        recordings=[]
        audit=[]
        with (HERE/"replay-samples.csv").open("w") as f:
            writer=csv.writer(f,lineterminator="\n")
            writer.writerow(("policy","sim_s","last_ir_s","apparent_C","left_N","right_N","tip_depth_mm"))
            for mode in POLICIES:
                original=next(r for r in ledger if (r["seed"],r["history"],r["tab"],r["policy"])==(2026193100,"011","narrow",mode))
                folder=Path(scratch)/mode
                folder.mkdir()
                cap=Capture(folder)
                replayed=run_trial((2026193100,"011","narrow",mode),cap)
                if original != replayed:
                    raise ValueError("Replay diverged from the recorded trial")
                recordings.append((original,cap))
                audit.append(dict(policy=mode,exact_ledger_match=True,frames=len(cap.rows),recorded_end_s=original["finish_s"]))
                writer.writerows((mode,*r) for r in cap.rows)
        n=max(len(c.rows) for _,c in recordings)
        target=HERE/"two-checks.mp4"
        args=["ffmpeg","-v","error","-y","-f","rawvideo","-pixel_format","rgb24","-video_size",f"{2*PANEL}x{HEIGHT}","-framerate",str(FPS),"-i","pipe:0","-an","-c:v","libx264","-threads","2","-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",str(target)]
        with subprocess.Popen(args,stdin=subprocess.PIPE) as movie:
            for i in range(n):
                frame=Image.new("RGB",(PANEL*2,HEIGHT),"#111a17")
                pen=ImageDraw.Draw(frame)
                pen.text((13,6),"One strip, two checks before immersion",font=font(25),fill="#f4f5ed")
                pen.text((13,40),"SO-ARM101    /    Narrow tab    /    First rise at the second reading",font=font(15),fill="#b6c8bf")
                for k,(row,cap) in enumerate(recordings):
                    j=min(i,len(cap.rows)-1)
                    t,ir_t,temp,left,right,depth=cap.rows[j]
                    with Image.open(cap.path/f"{j:04d}.jpg") as image:
                        frame.paste(image,(k*PANEL,HEADER+31))
                    x=k*PANEL+11
                    pen.text((x,HEADER),NAMES[k],font=font(20),fill=("#bcea80","#ffb778")[k])
                    # IR inset is continuous instrumentation. Below it list only scheduled controller samples.
                    reads=[f"{v:.1f}" for gate,v in zip(GATES,row["fresh_roi_C"]) if gate<=t+1e-6]
                    pen.text((x,HEADER+311),f"Readings (deg C)   {'   /   '.join(reads) or 'waiting'}",font=font(16),fill="white")
                    pen.text((x,HEADER+338),f"Pad loads   {left:.2f} / {right:.2f} N     Wet depth   {depth:.1f} mm",font=font(15),fill="#c4d1c9")
                    if i>=len(cap.rows):
                        status="Finished (last frame held)"
                    elif row["wet_s"] is not None and t>=row["wet_s"]:
                        status="First wet contact at %.2f s"%row["wet_s"]
                    elif row["command_s"] is not None and t>=row["command_s"]:
                        status="Dip commanded"
                    elif t<GATES[0]:
                        status="Acquire, test and regrasp the strip"
                    else:
                        status="Waiting for a qualifying pair" if k==0 else "Waiting for a hot sample"
                    pen.text((x,HEADER+366),f"{t:5.2f} s   {status}",font=font(16),fill=("#bcea80","#ffb778")[k])
                if i==round((8.7-.25)*FPS):
                    frame.save(HERE/"two-checks.jpg",quality=94)
                movie.stdin.write(frame.tobytes())
            movie.stdin.close()
            if movie.wait():
                raise RuntimeError("Movie encoding failed")
        (HERE/"replay-audit.json").write_text(json.dumps(dict(seed=2026193100,tab="narrow",history="011",fps=FPS,panels=audit),indent=2)+"\n")


if __name__=="__main__":
    main()
