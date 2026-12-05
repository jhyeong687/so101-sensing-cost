"""Replay the first held-out near-to-far scene behind the inspection slot."""
import json
import subprocess
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from experiment import BASE, OUT, base, scene
sys.path.insert(0,str(BASE))
from display import display_depth
from sensors import visual_options

DARK="#142126"
LIGHT="#f4f3eb"
SOFT="#b3c5c5"
BLUE="#8cdddc"
ORANGE="#ffb88b"
WIDTH,HEIGHT=1184,742


def font(n,bold=False):
    file="DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    mac="Arial Bold.ttf" if bold else "Arial.ttf"
    for name in ["/System/Library/Fonts/Supplemental/"+mac,"/usr/share/fonts/truetype/dejavu/"+file,
                 "/usr/share/fonts/dejavu-sans-fonts/"+file,file]:
        try: return ImageFont.truetype(name,n)
        except OSError: pass
    return ImageFont.load_default(size=n)


F={(n,b):font(n,b) for n in (14,16,18,20,22,24,28,32) for b in (False,True)}


def text(d,xy,s,n=18,color=LIGHT,b=False):
    d.text(xy,s,font=F[n,b],fill=color)


class Film:
    def __init__(self):
        self.model=None
        self.states=[]
        self.frames=[]

    def __call__(self,model,data,force):
        self.model=model
        self.states.append((float(data.time),data.qpos.copy(),float(data.joint("stroke").qpos[0])*1000,force))

    def render(self):
        # Render after all RGB/depth capture contexts are closed.
        model=self.model
        scratch=mj.MjData(model)
        with mj.Renderer(model,height=230,width=520) as renderer:
            for t,qpos,stroke,force in self.states:
                scratch.qpos[:]=qpos
                mj.mj_forward(model,scratch)
                renderer.update_scene(scratch,camera="operator",scene_option=visual_options())
                pixels=renderer.render().copy()
                assert (pixels[...,1].astype(int)-pixels[...,0].astype(int)>30).sum()>50,(t,"target absent in side view")
                img=Image.fromarray(pixels)
                d=ImageDraw.Draw(img)
                cam=scratch.camera("operator")
                p=scratch.geom("tip").xpos
                local=cam.xmat.reshape(3,3).T @ (p-cam.xpos)
                f=115/np.tan(np.radians(18))
                u=260+f*local[0]/-local[2]
                v=115-f*local[1]/-local[2]
                if 8<=u<512 and 8<=v<222: d.ellipse((u-6,v-6,u+6,v+6),outline="#ffe5a9",width=1)
                self.frames.append((t,img,stroke,force))


def tile(raw,phase,sensor):
    if sensor=="rgb": pixels=raw[phase+"_rgb"]
    else:
        z=display_depth(raw[phase+"_registered_m"])
        mix=np.clip((np.nan_to_num(z,nan=.50)-.25)/.2,0,1)[...,None]
        pixels=(np.array([69,187,172])*(1-mix)+np.array([251,182,79])*mix).astype(np.uint8)
        pixels[(z>.45)|(z<.25)|(~np.isfinite(z))]=[64,75,79]
    return Image.fromarray(pixels[85:275,150:490]).resize((208,116),Image.Resampling.NEAREST)


def main():
    ledger=json.loads((OUT/"evaluation.json").read_text())
    seed=ledger["seeds"][0]
    original=next(c for c in ledger["cases"] if c["seed"]==seed and c["masked"] and c["initial"]==0 and c["final"]==1)
    banks=[]
    for policy in ("commit","fresh_depth"):
        movie=Film()
        repeat=scene(seed,0,1,True,None,movie,policy)
        movie.render()
        assert repeat["policies"]==original["policies"] and repeat["pre"]==original["pre"] and repeat["post"]==original["post"]
        banks.append(movie.frames)
    assert [round(f[0],8) for f in banks[0]]==[round(f[0],8) for f in banks[1]]
    raw=np.load(OUT/original["raw"])
    tiles=[tile(raw,phase,kind) for phase in ("initial","after") for kind in ("rgb","depth")]
    boundary=next(i for i,f in enumerate(banks[0]) if f[0]>=.85)
    def draw(i,freeze=False):
        im=Image.new("RGB",(WIDTH,HEIGHT),DARK)
        d=ImageDraw.Draw(im)
        t=banks[0][i][0]
        seen=t>=.85
        text(d,(30,19),"When the rack moves, should the robot change its reach?",32,b=True)
        desc=("First plan" if t<.2 else "Rack receding during approach" if t<.85 else
              "Second observation" if freeze else "Execute the retained or revised reach")
        text(d,(32,69),f"{t:.2f} s    /    {desc}",20,BLUE,True)
        text(d,(802,70),"Held-out scene  ·  inspection slot",18,SOFT)
        for j,title in enumerate(["Keep the first reach","Reobserve wrist depth"]):
            x=30+j*570
            _,rgb,stroke,force=banks[j][i]
            d.rounded_rectangle((x,109,x+551,433),radius=5,fill="#1d2c30",outline="#476064")
            text(d,(x+14,119),title,22,b=True)
            reach=405 if j and seen else 285
            text(d,(x+360,124),f"Plan   {reach} mm",18,BLUE if j else ORANGE,True)
            im.paste(rgb,(x+15,158))
            stroke=0. if abs(stroke)<.005 else stroke
            text(d,(x+16,398),f"Target travel  {stroke:.2f} mm",18)
            text(d,(x+296,398),f"Contact  {force:.2f} N",18)
        text(d,(32,451),"What the wrist recorded",22,b=True)
        for k,img in enumerate(tiles):
            x=32+k*283
            new=k>=2
            text(d,(x,492),("0.850 s" if new else "0.000 s")+("  ·  RGB" if k%2==0 else "  ·  aligned depth"),16,SOFT)
            if seen or not new:
                im.paste(img,(x,522))
                measure=original["post" if new else "pre"]
                caption=f"{measure['depth_m']*1000:.1f} mm" if k%2 else f"Visible span  {measure['green_extent_px'][0]} × {measure['green_extent_px'][1]} px"
                text(d,(x,646),caption,16,BLUE if k%2 else SOFT)
            else:
                d.rectangle((x,522,x+207,637),fill="#223138")
                text(d,(x+18,566),"Not yet sampled",16,SOFT)
        if i==len(banks[0])-1:
            text(d,(32,688),"Retained plan missed. Re-observation led to contact.",22,BLUE,True)
        else:
            text(d,(32,692),"Circle marks the tool in the fixed side view. Both branches share the same approach.",18,SOFT)
        return im
    frames=[(0,False)]*14+[(i,False) for i in range(boundary)]+[(boundary,True)]*30
    frames += [(i,False) for i in range(boundary,len(banks[0]))]+[(len(banks[0])-1,False)]*48
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{WIDTH}x{HEIGHT}",
         "-framerate","25","-i","-","-an","-c:v","libx264","-preset","fast","-crf","18","-pix_fmt","yuv420p",
         "-movflags","+faststart",str(OUT/"rack-recheck.mp4")]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as ff:
        for i,freeze in frames:
            ff.stdin.write(draw(i,freeze).tobytes())
        ff.stdin.close()
        assert ff.wait()==0
    draw(len(banks[0])-1).save(OUT/"rack-recheck-poster.jpg",quality=94)
    (OUT/"replay-audit.json").write_text(json.dumps({"matched_all_five_policy_outcomes":True,"seed":seed,
        "initial":0,"final":1,"masked":True,"fps":25,"frames":len(frames),
        "sensing_sim_s":[0,.85],"real_contact_s":original["policies"]["fresh_depth"]["first_contact_s"]},indent=2)+"\n")


if __name__=="__main__":main()
