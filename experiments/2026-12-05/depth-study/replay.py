"""Synchronized side views of four freshly repeated physics trials."""
import json
import subprocess
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from run import OUT, run_motion
from display import display_depth
from sensors import visual_options

BG = "#111c22"
TEXT = "#edf1f0"
DIM = "#b9c5c6"
MINT = "#8bd8bf"
RED = "#ffac83"
GREY = "#53666b"
W, H = 1280, 792
FONTS = {}
for kind in ("reg","bold"):
    names = (["Arial.ttf","DejaVuSans.ttf"] if kind=="reg" else ["Arial Bold.ttf","DejaVuSans-Bold.ttf"])
    candidates = [Path("/System/Library/Fonts/Supplemental")/names[0],
                  Path("/usr/share/fonts/truetype/dejavu")/names[1],
                  Path("/usr/share/fonts/dejavu-sans-fonts")/names[1],
                  Path("/usr/share/fonts/dejavu")/names[1], names[1]]
    for size in (15,16,18,20,23,26,31,34):
        for candidate in candidates:
            try:
                FONTS[kind,size] = ImageFont.truetype(str(candidate),size)
                break
            except OSError:
                continue
        else:
            FONTS[kind,size] = ImageFont.load_default(size=size)


def label(draw, xy, string, size=18, colour=TEXT, bold=False):
    draw.text(xy,string,font=FONTS["bold" if bold else "reg",size],fill=colour)


class SideView:
    def __init__(self):
        self.renderer = None
        self.frames = []

    def __call__(self, model, data, stroke, peak, force):
        if self.renderer is None:
            self.renderer = mj.Renderer(model,height=220,width=392)
            self.scratch = mj.MjData(model)
        self.scratch.qpos[:] = data.qpos
        mj.mj_forward(model,self.scratch)
        self.renderer.update_scene(self.scratch,camera="operator",scene_option=visual_options())
        rgb = self.renderer.render().copy()
        tip_world = self.scratch.geom("tip").xpos.copy()
        cam = self.scratch.camera("operator")
        local = cam.xmat.reshape(3,3).T @ (tip_world-cam.xpos)
        f = 110/np.tan(np.radians(18))
        tip = (196+f*local[0]/-local[2], 110-f*local[1]/-local[2])
        self.frames.append((rgb,float(data.time),float(stroke*1000),float(peak*1000),
                            float(force),float(-tip_world[2]*1000+4),tip))

    def close(self):
        if self.renderer:
            self.renderer.close()


def strip(rawpath):
    rgb = Image.open(rawpath.with_suffix(".png")).crop((157,77,483,283)).resize((104,66))
    z=display_depth(np.load(rawpath.with_suffix(".npz"))["rgb_registered_axial_m"])[77:283,157:483]
    # Display only, with a fixed 250 to 450 mm teal/gold scale and separate backdrop.
    mix=np.clip((np.nan_to_num(z,nan=.5)-.25)/.20,0,1)[...,None]
    pixels=(np.array([70,188,175])*(1-mix)+np.array([255,182,76])*mix).astype(np.uint8)
    pixels[(z>.45)|(~np.isfinite(z))]=[48,60,65]
    depth = Image.fromarray(pixels).resize((104,66),Image.Resampling.NEAREST)
    return rgb,depth


def main():
    data=json.loads((OUT/"evaluation.json").read_text())
    seed=min(s["seed"] for s in data["scenes"])
    banks=[]
    raw=[]
    verified=[]
    for lev in range(2):
        scene=next(s for s in data["scenes"] if s["seed"]==seed and s["level"]==lev)
        raw.append(strip(OUT/scene["files"]))
        for policy in ["native","paired_swap"]:
            original=next(r for r in data["trials"] if (r["seed"],r["level"],r["policy"])==(seed,lev,policy))
            view=SideView()
            try:
                rerun=run_motion(seed,lev,original["selected_depth_m"],observer=view)
            finally:
                view.close()
            assert all(original[k]==v for k,v in rerun.items()), (original,rerun)
            banks.append(view.frames)
            verified.append(dict(level=lev,policy=policy,**rerun))
    def frame(index):
        image=Image.new("RGB",(W,H),BG)
        d=ImageDraw.Draw(image)
        label(d,(30,21),"The same image can require a different reach",34,bold=True)
        label(d,(32,69),"Wrist RGB is identical within the pair. Only the depth packet changes between columns.",20,DIM)
        t=banks[0][index][1]
        label(d,(1035,42),f"MuJoCo  {t:0.2f} s",23,MINT,bold=True)
        for j,name in enumerate(["Measured depth","Depth swapped within pair"]):
            label(d,(32+j*627,110),name,26,MINT if j==0 else RED,True)
        for i,bank in enumerate(banks):
            level,col=divmod(i,2)
            x=32+627*col
            y=153+level*264
            rgb,t,stroke,peak,force,tip_mm,tip=bank[index]
            d.rounded_rectangle((x,y,x+604,y+247),radius=6,fill="#1b292d",outline="#3b5054")
            label(d,(x+12,y+8),("Near slot","Far slot")[level],20,bold=True)
            depth=verified[i]["selected_depth_m"]*1000
            label(d,(x+143,y+9),f"Selected reach  {depth:.0f} mm",18,MINT if col==0 else RED)
            obs_img=Image.fromarray(rgb)
            od=ImageDraw.Draw(obs_img)
            u,v=tip
            if 8<=v<212 and 8<=u<384:
                od.ellipse((u-7,v-7,u+7,v+7),outline="#f9dda8",width=1)
            # Keep the scientific camera scale while reserving a row for the outcome.
            image.paste(obs_img.crop((0,0,392,176)),(x+10,y+42))
            label(d,(x+412,y+46),"Target travel",16,DIM)
            label(d,(x+412,y+68),f"{stroke:5.2f} mm",23,TEXT,True)
            label(d,(x+412,y+105),"Contact force",16,DIM)
            label(d,(x+412,y+126),f"{force:5.2f} N",23,TEXT,True)
            label(d,(x+412,y+165),"Peak travel",16,DIM)
            label(d,(x+412,y+185),f"{peak:5.2f} mm",20,RED if peak>9 else TEXT,True)
            if index==len(bank)-1:
                outcome=verified[i]["outcome"]
                label(d,(x+12,y+220),{"success":"Within target","miss":"No contact","overstroke":"Too deep"}[outcome],
                      16,MINT if outcome=="success" else RED,True)
        label(d,(32,689),"Wrist RGB / aligned depth",18,bold=True)
        for j,imgs in enumerate(raw):
            x=270+390*j
            label(d,(x,699),("Near","Far")[j],18,DIM,True)
            for k,img in enumerate(imgs):
                image.paste(img,(x+52+k*108,690))
        label(d,(32,761),"Corrected contact solver  /  fixed side view  /  ring marks the probe  /  safe travel 3–9 mm  /  playback 0.25×",16,DIM)
        return image
    # 100 Hz source measurements, shown at 25 frames/s (0.25 times normal speed).
    fps=25
    cmd=["ffmpeg","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}",
         "-framerate",str(fps),"-i","-","-an","-c:v","libx264","-preset","fast","-crf","18",
         "-pix_fmt","yuv420p","-movflags","+faststart",str(OUT/"depth-contact-replay.mp4")]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as ff:
        for i in [0]*16+list(range(len(banks[0])))+[len(banks[0])-1]*53:
            im=frame(i)
            ff.stdin.write(im.tobytes())
        ff.stdin.close()
        assert ff.wait()==0
    frame(len(banks[0])-1).save(OUT/"depth-contact-replay.jpg",quality=94)
    (OUT/"replay-audit.json").write_text(json.dumps({"seed":seed,"sample_count_each":len(banks[0]),
        "fps":fps,"contact_solver":"corrected; see initial-solver/ for the first pass","physics_matches_evaluation_exactly":True,"runs":verified},indent=2)+"\n")

if __name__=="__main__":
    main()
