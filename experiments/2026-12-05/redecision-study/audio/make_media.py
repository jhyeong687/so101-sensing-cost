"""Compare the actual second motions and the two observations on the same development seed."""
import csv
import json
import subprocess
import tempfile
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image,ImageDraw

import run_redecision as study
import replay as earlier
from sensors import visual_options

HERE=study.HERE
SEED,STIFF,LOAD=study.SEEDS[0],800,22
W,H=600,344


def render(mode, folder, *, seed=SEED, stiffness=STIFF, last_step=8000, decide=None, audio_path=None):
    renderer=None
    camera=mj.MjvCamera()
    options=visual_options()
    frames=[]

    def sample(model,data,i,release1,release2):
        nonlocal renderer
        if i>last_step:
            return
        if renderer is None:
            renderer=mj.Renderer(model,height=H,width=W)
            p=data.body("canister_1").xpos.copy()
            camera.lookat[:]=(p[0],p[1],.044)
            camera.distance=.164
            camera.azimuth,camera.elevation=144.,-20.
        renderer.update_scene(data,camera=camera,scene_option=options)
        Image.fromarray(renderer.render()).save(folder/f"{mode}-{len(frames):03d}.png",compress_level=1)
        force=np.maximum(0,study.first.read_taxels(model,data)[:,:,2]).sum(axis=1)
        frames.append((float(data.time),float(82.414-1000*sum(data.qpos[5:7])),*map(float,force)))
    try:
        row=study.simulate((seed,stiffness,LOAD,mode,None),sample,decide,export_microphone=audio_path)
    finally:
        if renderer is not None:
            renderer.close()
    assert np.allclose([f[0] for f in frames],np.arange(last_step//40+1)/50,rtol=0,atol=1e-8)
    return row,frames


def main():
    modes=("fresh","stale")
    with (HERE/"journal.csv").open() as f:
        archived={r["mode"]:r for r in csv.DictReader(f) if int(r["seed"])==SEED and int(r["stiffness_N_m"])==STIFF and int(r["second_gap_command_mm"])==LOAD}
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        data=[render(mode,folder) for mode in modes]
        for mode,(row, _) in zip(modes,data):
            assert all(row[k]==archived[mode][k] for k in ("decision1","decision2","gate2_state_sha256","original_mic_through_gate2_sha256"))
            assert all(abs(float(archived[mode][k])-row[k])<1e-9 for k in ("final_gap_mm","final_left_N","final_right_N","first_score_dBFS","policy_second_dBFS"))
        args=["ffmpeg","-v","error","-y","-f","rawvideo","-pixel_format","rgb24","-video_size","1248x616","-framerate","50",
              "-i","pipe:0","-i",str(study.wav_path(SEED,STIFF,LOAD)),"-t","4","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",
              "-c:a","aac","-b:a","144k","-map_metadata","-1","-movflags","+faststart",str(HERE/"redecision.mp4")]
        fonts={s:earlier.font(s,b) for s,b in ((14,False),(16,False),(18,True),(21,True),(26,True))}
        with subprocess.Popen(args,stdin=subprocess.PIPE) as ff:
            for j in range(201):
                t=j/50
                image=Image.new("RGB",(1248,616),earlier.BG)
                d=ImageDraw.Draw(image)
                d.text((16,12),"The first hold was correct. What changes under a second load?",font=fonts[26],fill=earlier.FG)
                d.text((16,50),"Same sample, robot commands and first observation. Audio track follows the current-microphone trial.",font=fonts[16],fill=earlier.DIM)
                d.text((1232,15),f"{t:.2f} s",font=fonts[21],anchor="ra",fill=earlier.FG)
                for n,(mode,title,x,col) in enumerate(zip(modes,("FRESH MICROPHONE","REPLAYED FIRST OBSERVATION"),(16,632),(earlier.GREEN,earlier.BLUE))):
                    row,frames=data[n]
                    _,gap,left,right=frames[j]
                    d.text((x,84),title,font=fonts[18],fill=col)
                    with Image.open(folder/f"{mode}-{j:03d}.png") as shot:
                        image.paste(shot,(x,112))
                    if t<2.25:
                        action,window="Apply first proof grip","First microphone window  1.00-2.25 s"
                    elif t<3.5:
                        action,window="Hold after first check","First microphone window  1.00-2.25 s"
                    else:
                        action="Release" if row["decision2"]=="release" else "Keep holding"
                        window="New microphone window  2.25-3.50 s" if mode=="fresh" else "Old microphone window  1.00-2.25 s"
                    d.text((x,464),action,font=fonts[21],fill=col)
                    d.text((x,495),window,font=fonts[16],fill=earlier.FG)
                    d.text((x,521),f"Jaw  {gap:.1f} mm      Left  {left:.2f} N      Right  {right:.2f} N",font=fonts[16],fill=earlier.FG)
                a,b,y=16,1232,563
                d.line((a,y,b,y),fill="#515e54",width=3)
                d.line((a,y,a+(b-a)*t/4,y),fill=earlier.GREEN,width=3)
                for mark,label in ((2.25,"First check"),(2.55,"Load step"),(3.5,"Recheck")):
                    x=a+(b-a)*mark/4
                    d.line((x,y-5,x,y+6),fill=earlier.DIM,width=2)
                    d.text((x,y+10),label,font=fonts[14],anchor="mt",fill=earlier.DIM)
                if j==200:
                    image.save(HERE/"redecision-poster.png")
                else:
                    ff.stdin.write(image.tobytes())
            ff.stdin.close()
            if ff.wait()!=0: raise RuntimeError("Video encoding failed")
    check=dict(seed=SEED,stiffness_N_m=STIFF,second_gap_command_mm=LOAD,clip_physical_s=[0,4.],poster_s=4.,
               final_grading_s=4.15,source_WAV=study.wav_path(SEED,STIFF,LOAD).name,visual_fps=50,frames=200,
               endpoint_and_decision_match=True,gate2_hash=data[0][0]["gate2_state_sha256"])
    (HERE/"replay-check.json").write_text(json.dumps(check,indent=2)+"\n")


if __name__=="__main__":
    main()
