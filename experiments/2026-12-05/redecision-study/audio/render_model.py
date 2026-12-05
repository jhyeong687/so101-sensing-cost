"""Replay the recorded model actions in each acoustic scene; save matched physical videos."""
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

import make_media as camera
import model_grip
import run_redecision as sim
from replay import BG, BLUE, DIM, FG, GREEN, font

PUBLIC = model_grip.ROOT/"docs/sensing-feedback/acoustic-runs"
RATE = 50
SIZE = (1248,616)


def load(path):
    return json.loads(path.read_bytes())


def render_scene(folder, output):
    reference = {r["mode"]:r for r in load(folder/"result.json")}
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as temp:
        working = Path(temp)
        frames = {}
        for mode in ("fresh", "stale"):
            row = reference[mode]
            def decide(samples, start, now):
                gate = "first" if now == sim.G1*sim.DT else mode
                return load(folder/gate/"response.json")["action"]["action"] == "release"
            outcome, frames[mode] = camera.render(mode, working, seed=row["seed"], stiffness=row["stiffness_N_m"],
                last_step=sim.END,decide=decide,audio_path=working/"physical-mic.wav" if mode=="fresh" else None)
            if outcome != row:
                raise ValueError("Model action replay differs from the original graded execution")
        fonts = {n:font(n,n>=19) for n in (14,16,19,24)}
        path = output/"replay.mp4"
        with subprocess.Popen(["ffmpeg","-nostdin","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24",
                "-s","1248x616","-r",str(RATE),"-i","pipe:0","-i",str(working/"physical-mic.wav"),
                "-c:v","libx264","-pix_fmt","yuv420p","-crf","18","-c:a","aac","-b:a","160k",
                "-t",str(sim.END*sim.DT),"-movflags","+faststart","-map_metadata","-1",str(path)],stdin=subprocess.PIPE) as proc:
            for j in range(len(frames["fresh"])):
                t = j/RATE
                canvas = Image.new("RGB",SIZE,BG)
                draw = ImageDraw.Draw(canvas)
                draw.text((16,10),"Astra  /  Acoustic proof grip",font=fonts[24],fill=FG)
                draw.text((16,46),"Audio follows the fresh branch. Both branches share the first model decision.",font=fonts[16],fill=DIM)
                draw.text((1231,13),f"MuJoCo  {t:.2f} s",font=fonts[19],fill=FG,anchor="ra")
                for mode,x,color in (("fresh",16,GREEN),("stale",632,BLUE)):
                    row = reference[mode]
                    draw.text((x,82),"Updated sound" if mode=="fresh" else "Initial sound replayed",font=fonts[19],fill=color)
                    with Image.open(working/f"{mode}-{j:03d}.png") as camera_view:
                        canvas.paste(camera_view,(x,113))
                    _,gap,left,right = frames[mode][j]
                    if t < 2.25:
                        value,window = "First proof grip", "Waiting for the first observation"
                    elif row["decision1"] == "release":
                        value,window = "Astra: release", "Final decision at 2.25 s  /  sound from 1.00 to 2.25 s"
                    elif t < 3.50:
                        value,window = "Astra: hold", "First sound from 1.00 to 2.25 s"
                    else:
                        value = "Astra: " + row["decision2"]
                        window = "Second input from 2.25 to 3.50 s" if mode=="fresh" else "Second input from 1.00 to 2.25 s"
                    draw.text((x,468),value,font=fonts[24],fill=color)
                    draw.text((x,505),window,font=fonts[16],fill=FG)
                    draw.text((x,544),f"Jaw {gap:.1f} mm   /   L {left:.2f} N   /   R {right:.2f} N",font=fonts[16],fill=FG)
                if j==185:
                    canvas.save(output/"poster.webp",quality=90)
                proc.stdin.write(canvas.tobytes())
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("ffmpeg failed")
        meta = subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(path)])
        streams = json.loads(meta)["streams"]
        visual, audio = streams
        if (visual["width"],visual["height"])!=SIZE or len(frames["fresh"])!=int(visual["nb_frames"]) or int(audio["sample_rate"])!=48000:
            raise ValueError("Media verification failed")
        return dict(scene=folder.name,seed=row["seed"],stiffness_N_m=row["stiffness_N_m"],duration_s=sim.END*sim.DT,
                    verified_frames=int(visual["nb_frames"]),video_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    audio_branch="fresh",outcomes=reference)


def main():
    if not (model_grip.RUN/"results.json").is_file():
        raise SystemExit("The six real acoustic scenes are still pending")
    scenes = [render_scene(folder,PUBLIC/folder.name) for folder in sorted(model_grip.RUN.glob("scene-*"))]
    if len(scenes) != 6:
        raise ValueError("Incomplete acoustic replay set")
    (PUBLIC/"index.json").write_text(json.dumps(scenes,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    main()
