"""Record a deep bilateral grasp for the operator demo, separate from policy trials."""
import json
from pathlib import Path
import sys

import mujoco as mj
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'environment'))
from bench_capture import bench_targets, colorize, DEPTH_RAMP, DEPTH_SCALE, smoothstep
from kinematics import set_jaw_gap, solve_ik
from sensors import CameraRig, read_taxels, visual_options
from preview_rig import render_view

OUT=ROOT/'docs/media/grasp'
FILM=ROOT/'runs/grasp-film'
PHASES=((1.35,'approach'),(2.,'close'),(2.15,'hold'),(2.8,'lift'),(3.25,'hold_lift'),
        (3.90,'lower'),(4.,'hold'),(4.6,'release'),(5.5,'retract'))


def grasp_poses(model,data,down_z=.006,lift_m=.045):
    ready,_=bench_targets(model,data)
    down=solve_ik(model,data,[.190,.046,down_z],-4.)
    data.qpos[:5]=down
    mj.mj_forward(model,data)
    lifted=solve_ik(model,data,[.190,.046,down_z+lift_m],-4.)
    data.qpos[:5]=ready
    mj.mj_forward(model,data)
    return ready,down,lifted


def drive_grasp(model,data,t,poses,gap_mm=22.):
    ready,down,lifted=poses
    approach=smoothstep((t-.25)/.90)-smoothstep((t-4.45)/.70)
    lift=smoothstep((t-2.15)/.65)-smoothstep((t-3.25)/.65)
    closed=smoothstep((t-1.35)/.65)-smoothstep((t-4.)/.60)
    data.ctrl[:5]=ready+(down-ready)*approach+(lifted-down)*lift
    set_jaw_gap(model,data,72.-(72.-gap_mm)*closed)


# Surveyed sample and command sequence for the 15 s operator commissioning trial.
CAN_PHASES=((.2,"ready"),(1.75,"approach"),(3.1,"gentle_close"),(3.9,"hold"),(5.2,"lift"),
            (5.9,"hold_lift"),(7.15,"lower"),(7.45,"hold"),(8.35,"release"),(8.85,"ready"),
            (10.4,"strong_close"),(11.5,"hold"),(12.4,"ease"),(13.6,"release"),(15.,"retract"))


def can_controller(model,data):
    ready,down,lifted=grasp_poses(model,data,.024,.025)
    def drive(t):
        approach=smoothstep((t-.2)/1.55)-smoothstep((t-13.6)/1.4)
        lift=smoothstep((t-3.9)/1.3)-smoothstep((t-5.9)/1.25)
        data.ctrl[:5]=ready+(down-ready)*approach+(lifted-down)*lift
        gap=(72.-46.*smoothstep((t-1.75)/1.35)+14.*smoothstep((t-7.45)/.9)
             -19.*smoothstep((t-8.85)/1.55)+5.*smoothstep((t-11.5)/.9)
             +46.*smoothstep((t-12.4)/1.2))
        set_jaw_gap(model,data,gap)
    return drive


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    FILM.mkdir(parents=True,exist_ok=True)
    model=mj.MjModel.from_xml_path(str(ROOT/'environment/preview_scene.xml'))
    data=mj.MjData(model)
    poses=grasp_poses(model,data)
    sensors=CameraRig(model)
    camera=mj.Renderer(model,height=480,width=640)
    opt=visual_options()
    source=json.loads((ROOT/'docs/media/trace.json').read_text())
    trace={k:source[k] for k in ('dt_s','taxel_xyz_mm','tactile_Nscale','tactile_palette')}
    trace.update(duration_s=5.5,kind='deep grasp commissioning; simulation only',frames=[])
    target=model.geom('wall_1').id
    skins=[model.geom(s+'_skin').id for s in ('left','right')]
    table=model.geom('table').id
    grasp_z=None
    min_clearance=float('inf')
    holding=[]
    sample_rows=[]
    all_depths=[[],[]]
    try:
        for n in range(1,2751):
            t=(n-1)*model.opt.timestep
            drive_grasp(model,data,t,poses)
            mj.mj_step(model,data)
            mj.mj_forward(model,data)
            t=round(n*model.opt.timestep,5)
            if n%5: continue
            z=float(data.body('canister_1').xpos[2])
            if t==.25: grasp_z=z
            f=read_taxels(model,data)
            sums=f[:,:,2].sum(axis=1)
            if 2.35<=t<=3.75: holding.append(float(min(sums)))
            for k,skin in enumerate(skins):
                min_clearance=min(min_clearance,mj.mj_geomDistance(model,data,skin,table,1.,None))
                if t==2.:
                    for contact in data.contact:
                        if {int(contact.geom1),int(contact.geom2)}=={skin,target}:
                            local=data.geom_xmat[target].reshape(3,3).T@(contact.pos-data.geom_xpos[target])
                            all_depths[k].append(float(1000*(model.geom_size[target,2]-local[2])))
            contact_pixels=[]
            focus=np.array([.190,.046,.030+.55*max(0,z-.0144)])
            eye=focus+np.array([.25,.14,.072])
            forward=(focus-eye)/np.linalg.norm(focus-eye)
            right=np.cross(forward,[0,0,1]);right/=np.linalg.norm(right)
            up=np.cross(right,forward)
            for skin in skins:
                positions=[];weights=[]
                for ci,c in enumerate(data.contact):
                    if {int(c.geom1),int(c.geom2)}!={skin,target}: continue
                    wrench=np.zeros(6);mj.mj_contactForce(model,data,ci,wrench)
                    if wrench[0]>0:
                        positions.append(c.pos.copy());weights.append(wrench[0])
                if not weights:
                    contact_pixels.append(None);continue
                delta=np.average(positions,axis=0,weights=weights)-eye
                scale=(480/2)/(.192*np.dot(forward,delta))
                contact_pixels.append([round(320+scale*np.dot(right,delta),1),round(240-scale*np.dot(up,delta),1)])
            sample_rows.append({'t':t,'normal_N':sums.round(5).tolist(),'object_z_m':z,'contact_px':contact_pixels})
            keyframe=n%125==0
            if not keyframe and n%20: continue
            # A fixed viewing direction tracks height, keeping both inner pads visible.
            im=render_view(camera,data,opt,eye,focus,np.array([0.,0.,1.]),.192)
            if n%20==0: im.save(FILM/f'{n:04d}.jpg',quality=93)
            if not keyframe: continue
            ix=len(trace['frames'])
            fig={}
            def save(channel,image):
                file=f'{ix:03d}-{channel}.webp'
                image.save(OUT/file,quality=89)
                fig[channel]='media/grasp/'+file
            save('close',im)
            rgb,depth=sensors.read(data)
            for key,image in rgb.items():save(key,Image.fromarray(image))
            save('depth',Image.fromarray(colorize(depth,DEPTH_SCALE,DEPTH_RAMP)))
            trace['frames'].append(dict(fig,t=t,phase=next(p for end,p in PHASES if t<=end),
                    normal_N=sums.round(6).tolist(),taxels_N=f[:,:,2].round(7).tolist(),
                    taxels_xyz_N=f.round(7).tolist(),object_z_m=z))
    finally:
        camera.close()
        sensors.close()
    audit={'sample_height_mm':44,'deepest_contact_below_lid_mm':[round(max(side),2) for side in all_depths],
           'minimum_skin_table_clearance_mm':round(min_clearance*1000,2),
           'lift_mm':round((max(r['object_z_m'] for r in sample_rows)-grasp_z)*1000,2),
           'minimum_bilateral_pad_N_during_carry':round(min(holding),3),'carry_interval_s':[2.35,3.75],
           'final_pad_N':sample_rows[-1]['normal_N']}
    assert min(audit['deepest_contact_below_lid_mm'])>29 and min_clearance>0 and audit['lift_mm']>40 and min(holding)>1
    assert max(sample_rows[-1]['normal_N'])==0
    trace['audit']=audit
    (OUT/'trace.json').write_text(json.dumps(trace,separators=(',',':'),allow_nan=False)+'\n')
    (OUT/'force.json').write_text(json.dumps(sample_rows,separators=(',',':'),allow_nan=False)+'\n')
    print(audit,flush=True)

if __name__=='__main__':
    main()
