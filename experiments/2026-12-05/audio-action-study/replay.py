"""Re-render two registered development conditions without changing the frozen study code."""
import csv
import json
import subprocess
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import run
from sensors import AudioMic, read_taxels, visual_options

HERE = Path(__file__).resolve().parent
SEED, MATERIAL, FPS = 2026190100, 520, 50
W, H = 600, 344
CANVAS = (1248, 592)
MODES = ("coherent","shell_muted")
GREEN, BLUE = "#b9e98b", "#8bd7e6"
BG, FG, DIM = "#111916", "#ebf1eb", "#aebeb5"


def font(size, bold=False):
    family = "Arial Bold.ttf" if bold else "Arial.ttf"
    for path in (Path("/System/Library/Fonts/Supplemental") / family,
                 Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def observe(mode, root):
    times, records, blocks = [], [], []
    renderer = None
    camera = mj.MjvCamera()
    options = visual_options()
    target = None

    def capture(model,data):
        nonlocal renderer, target
        if renderer is None:
            renderer = mj.Renderer(model,height=H,width=W)
            target = data.body("canister_1").xpos.copy()
            camera.lookat[:] = (target[0],target[1],.044)
            camera.distance = .163
            camera.azimuth, camera.elevation = 144., -20.
        renderer.update_scene(data,camera=camera,scene_option=options)
        Image.fromarray(renderer.render()).save(root / f"{mode}-{len(times):03d}.png",compress_level=1)
        times.append(float(data.time))
        forces = np.maximum(0,read_taxels(model,data)[:,:,2]).sum(axis=1)
        records.append((float(82.414-1000*sum(data.qpos[5:7])),*map(float,forces)))

    previous_set = run.set_jaw_gap
    jaw_commands = 0

    def apply_gap(model,data,gap):
        nonlocal jaw_commands
        previous_set(model,data,gap)
        jaw_commands += 1
        # The once-only setup command precedes mj_forward. The next call begins physics step zero.
        if jaw_commands == 2:
            assert data.time == 0
            capture(model,data)

    class FilmedShell(run.CanShell):
        def __init__(self, model):
            super().__init__(model)
            noise = int(np.random.SeedSequence([SEED,787]).generate_state(1)[0])
            self.monitor = AudioMic(model,noise)

        def update(self,data):
            hits = super().update(data)
            blocks.append(self.monitor.sample_step(data,hits if mode=="coherent" else ()))
            if len(blocks) % 40 == 0:
                capture(self.model,data)
            return hits

    try:
        with patch.object(run,"CanShell",FilmedShell), patch.object(run,"set_jaw_gap",apply_gap):
            result = run.simulate((SEED,MATERIAL,mode,None))
    finally:
        if renderer is not None:
            renderer.close()
    return result, np.asarray(times), np.asarray(records), np.concatenate(blocks)


def main():
    with (HERE/"decisions.csv").open() as f:
        source = {r["mode"]:r for r in csv.DictReader(f) if int(r["seed"])==SEED and int(r["stiffness"])==MATERIAL}
    with tempfile.TemporaryDirectory() as folder:
        tmp=Path(folder)
        results, times, records, waves = zip(*(observe(mode,tmp) for mode in MODES))
        verify={}
        for mode,r,t,x,w in zip(MODES,results,times,records,waves):
            row = source[mode]
            assert r["state_sha256"]==row["state_sha256"] and r["mic_sha256"]==row["mic_sha256"] and r["action"]==row["action"]
            refs=[float(row[k]) for k in ("actual_final_gap_mm","final_left_N","final_right_N")]
            assert np.allclose(x[-1],refs,rtol=0,atol=1e-9) and len(w)==144000
            assert np.allclose(t,np.arange(151)/FPS,rtol=0,atol=1e-8)
            old=run.donor_pcm(HERE/"wav"/f"{SEED}-{MATERIAL}-{'probe' if mode=='coherent' else 'shell-muted'}.wav")
            assert np.max(np.abs(old - w[:len(old)])) <= 1.3e-7
            verify[mode]=dict(action=r["action"],actual_final_gap_mm=x[-1,0],left_N=x[-1,1],right_N=x[-1,2],
                              state_sha256=r["state_sha256"],matched_existing_ledger=True,matched_probe_wave=True)
        assert np.allclose(records[0][:112],records[1][:112],rtol=0,atol=1e-9)
        stereo = np.column_stack(waves)
        with wave.open(str(tmp/"stereo.wav"),"wb") as f:
            f.setparams((2,2,48_000,0,"NONE","not compressed"))
            f.writeframes(np.rint(np.clip(stereo,-1,1)*32767).astype("<i2").tobytes())
        cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-f","rawvideo","-pixel_format","rgb24",
             "-video_size","1248x592","-framerate",str(FPS),"-i","pipe:0","-i",str(tmp/"stereo.wav"),
             "-c:v","libx264","-crf","18","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k",
             "-map_metadata","-1","-movflags","+faststart",str(HERE/"proof-grip-replay.mp4")]
        fonts={s:font(s,b) for s,b in [(13,False),(16,False),(17,True),(18,False),(21,True),(27,True)]}
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as ff:
            for j, t in enumerate(times[0]):
                img=Image.new("RGB",CANVAS,BG)
                d=ImageDraw.Draw(img)
                d.text((18,12),"What changes when the robot hears the can yield?",font=fonts[27],fill=FG)
                d.text((19,53),"Same simulated can, placement and test grip",font=fonts[16],fill=DIM)
                d.text((1228,20),f"MuJoCo  {t:0.2f} s",anchor="ra",font=fonts[18],fill=FG)
                for col,(mode,start,title,color) in enumerate(zip(MODES,(16,632),("COHERENT MIC","SHELL SOUND MUTED"),(GREEN,BLUE))):
                    d.text((start,82),title,font=fonts[17],fill=color)
                    with Image.open(tmp/f"{mode}-{j:03d}.png") as shot:
                        img.paste(shot,(start,110))
                    action=("Release" if results[col]["action"]=="release" else "Keep holding") if t>2.25 else "Apply the test grip"
                    d.text((start,464),action,font=fonts[21],fill=color)
                    gap,left,right=records[col][j]
                    d.text((start,496),f"Jaw gap  {gap:0.1f} mm      Left  {left:0.2f} N     Right  {right:0.2f} N",font=fonts[16],fill=FG)
                x0,x1,y=16,1232,552
                d.line((x0,y,x1,y),fill="#415048",width=3)
                mark=x0+(x1-x0)*2.25/3
                d.line((mark,y-8,mark,y+8),fill=DIM,width=2)
                d.line((x0,y,x0+(x1-x0)*t/3,y),fill=GREEN,width=3)
                d.text((mark,y+11),"2.25 s decision",anchor="mt",font=fonts[13],fill=DIM)
                d.text((x0,y+11),"Audio channels follow the left and right panels",font=fonts[13],fill=DIM)
                if j==150:
                    img.save(HERE/"proof-grip-poster.png")
                else:
                    ff.stdin.write(img.tobytes())
            ff.stdin.close()
            if ff.wait()!=0:
                raise RuntimeError("Video encoding failed")
    (HERE/"replay-check.json").write_text(json.dumps(dict(seed=SEED,stiffness_N_m=MATERIAL,frames=150,fps=FPS,
                duration_s=3,first_rendered_sample_s=0.,poster_s=3.,decision_s=2.25,conditions=verify),indent=2)+"\n")


if __name__=="__main__":
    main()
