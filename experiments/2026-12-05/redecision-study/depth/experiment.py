"""Commit, wait and revise a reach on a physically moving compliant stage."""
import argparse
import collections
import hashlib
import importlib.util
import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np

OUT = Path(__file__).resolve().parent
BASE = OUT.parents[1]/"depth-study"
SPEC = importlib.util.spec_from_file_location("single_depth_fixture",BASE/"run.py")
base=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(base)
LEVELS=base.LEVELS
POLICIES=("commit", "fresh_depth", "stale_depth", "forced_flip", "fresh_rgb_scale")
SEEDS={"development":range(2026167100,2026167102),"evaluation":range(2026167200,2026167208)}
SECOND=850


def smooth(f):
    f=np.clip(f,0.,1.)
    return float(f*f*(3-2*f))


def fixture(seed, initial, masked):
    params=base.scene_params(seed,initial)
    if masked:
        # A broad pad behind a narrower inspection slot keeps both physical
        # edges out of the optical aperture even after a near-to-far move.
        params["half_x"]*=2.5
        params["half_y"]*=2.5
    original,_=base.fixture(params)
    with tempfile.TemporaryDirectory() as tmp:
        xml=Path(tmp)/"stage.xml"
        mj.mj_saveLastXML(str(xml),original)
        tree=ET.parse(xml)
    world=tree.find("worldbody")
    face=world.find("body[@name='target']")
    world.remove(face)
    carrier=ET.SubElement(world,"body",{"name":"rack"})
    ET.SubElement(carrier,"joint",{"name":"rack_slide","type":"slide","axis":"0 0 -1","damping":"32"})
    ET.SubElement(carrier,"inertial",{"pos":"0 0 0","mass":".45","diaginertia":".0008 .0008 .0008"})
    carrier.append(face)
    ET.SubElement(tree.find("actuator"),"position",{"name":"rack_servo","joint":"rack_slide","kp":"12000"})
    if masked:
        for name,x,y,w,h in [("left",-.184,0,.150,.2),("right",.184,0,.150,.2),
                             ("upper",0,.119,.034,.105),("lower",0,-.119,.034,.105)]:
            ET.SubElement(world,"geom",{"name":"mask_"+name,"type":"box","pos":f"{x} {y} -.233",
                                       "size":f"{w} {h} .002","rgba":".19 .21 .225 1"})
    model=mj.MjModel.from_xml_string(ET.tostring(tree.getroot(),encoding="unicode"))
    for name in ("tip","face"):
        geom=model.geom(name).id
        model.geom_solref[geom]=[.003,1]
        model.geom_solimp[geom,:3]=[.98,.998,.0005]
    model.jnt_solref[model.joint("stroke").id]=[.004,1]
    return model,params


def sample(rig, model, data):
    images,native=rig.read(data)
    rgb=images["wrist_rgb"]
    aligned=base.register(model,data,native)
    green=rgb[...,1].astype(int)-rgb[...,0].astype(int)>30
    y,x=np.nonzero(green)
    # Use central, actually visible green pixels; the parked probe can occlude the centre.
    rx=np.abs(x-np.median(x)) < max(8,(x.max()-x.min())*.35)
    ry=np.abs(y-np.median(y)) < max(6,(y.max()-y.min())*.35)
    roi=aligned[y[rx&ry],x[rx&ry]]
    roi=roi[np.isfinite(roi)]
    assert len(roi)>50
    extent=[int(x.max()-x.min()+1),int(y.max()-y.min()+1)]
    return {"t_s":round(data.time,6),"depth_m":float(np.median(roi)),"green_extent_px":extent,
            "valid_roi_pixels":len(roi),"rgb_hash":hashlib.sha256(rgb.tobytes()).hexdigest()},rgb,native,aligned


def select(policy, first, second):
    initial=int(np.argmin(abs(LEVELS-first["depth_m"])))
    if policy=="forced_flip": return 1-initial
    if policy=="commit": return initial
    if policy=="fresh_rgb_scale":
        # Calibrated initial range, second image only. A fixed-size face should
        # scale inversely with range if its outline remains visible.
        ratio=np.sqrt(np.prod(first["green_extent_px"])/np.prod(second["green_extent_px"]))
        estimate=float(first["depth_m"]*ratio)
    else:
        source=second if policy=="fresh_depth" else first
        estimate=source["depth_m"]
    return int(np.argmin(abs(LEVELS-estimate)))


def contacts(model,data):
    ids={model.geom("tip").id,model.geom("face").id}
    forces=[]
    for i,c in enumerate(data.contact):
        if {c.geom1,c.geom2}==ids:
            wrench=np.zeros(6)
            mj.mj_contactForce(model,data,i,wrench)
            forces.append(float(wrench[0]))
    return sum(forces)


def evaluate(model,boundary,chosen,observer=None):
    data=mj.MjData(model)
    mj.mj_copyData(data,model,boundary)
    assert np.array_equal(data.qpos,boundary.qpos) and np.array_equal(data.qvel,boundary.qvel)
    a=model.actuator("linear").id
    start=data.ctrl[a]
    target=base.TIP_START_M+LEVELS[chosen]+base.HOLD_DOWN_M
    peak=0.
    max_force=0.
    contact_t=None
    for i in range(1050):
        data.ctrl[a]=start+(target-start)*smooth((i+1)/800)
        mj.mj_step(model,data)
        stroke=float(data.joint("stroke").qpos[0])*1000
        peak=max(peak,stroke)
        f=contacts(model,data)
        max_force=max(max_force,f)
        if f>.005 and contact_t is None:
            contact_t=round(data.time,6)
        if observer is not None and (i+1)%20==0:
            observer(model,data,f)
    outcome=("miss" if contact_t is None else "overstroke" if peak>9 else "short" if stroke<3 else "success")
    return dict(selected_level=chosen,outcome=outcome,success=outcome=="success",peak_stroke_mm=peak,
                final_stroke_mm=stroke,first_contact_s=contact_t,peak_force_N=max_force)


def scene(seed,initial,final,masked,folder,observer=None,replay_policy=None):
    model,p=fixture(seed,initial,masked)
    data=mj.MjData(model)
    mj.mj_forward(model,data)
    rack=model.actuator("rack_servo").id
    a=model.actuator("linear").id
    # These stage labels/control are assigned by the environment, never passed to select().
    travel=base.scene_params(seed,final)["distance"] - p["distance"]
    rig=base.CameraRig(model)
    try:
        pre=sample(rig,model,data)
        if observer is not None:
            observer(model,data,0.)
        initial_guess=select("commit",pre[0],pre[0])
        staging=min(LEVELS[initial_guess]-.100,.200)+base.TIP_START_M
        premature=0.
        for i in range(SECOND):
            t=(i+1)/1000
            data.ctrl[a]=staging*smooth(t/.55)
            data.ctrl[rack]=travel*smooth((t-.20)/.32)
            mj.mj_step(model,data)
            premature=max(premature,contacts(model,data))
            if observer is not None and (i+1)%20==0:
                observer(model,data,0.)
        mj.mj_forward(model,data)
        post=sample(rig,model,data)
        if observer is not None:
            observer(model,data,premature)
    finally:
        rig.close()
    gid=model.geom("face").id
    true_d=-(data.geom_xpos[gid,2]+model.geom_size[gid,2])
    assert premature<.005 and abs(true_d-base.scene_params(seed,final)["distance"])<.0002,(true_d,travel)
    name=f"{seed}-{'slot' if masked else 'open'}-{initial}{final}"
    if folder is not None:
        np.savez_compressed(folder/(name+".npz"),initial_rgb=pre[1],initial_native_m=pre[2],initial_registered_m=pre[3],
                        after_rgb=post[1],after_native_m=post[2],after_registered_m=post[3],qpos_t1=data.qpos,qvel_t1=data.qvel)
    rows={}
    for policy in POLICIES:
        chosen=select(policy,pre[0],post[0])
        result=evaluate(model,data,chosen,observer if policy==replay_policy else None)
        rows[policy]={**result,"revised":bool(chosen!=initial_guess)}
    return dict(seed=seed,initial=initial,final=final,masked=masked,initial_plan=initial_guess,
                initial_ground_truth_m=p["distance"],final_ground_truth_m=true_d,
                rack_command_delta_m=travel,rack_actual_delta_m=float(data.joint("rack_slide").qpos[0]),
                active_tip_travel_m=float(data.joint("travel").qpos[0]),premature_contact_N=premature,
                pre=pre[0],post=post[0],raw=str((folder/(name+".npz")).relative_to(OUT)) if folder is not None else None,policies=rows)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--split",choices=SEEDS,required=True)
    args=ap.parse_args()
    folder=OUT/"raw"/args.split
    folder.mkdir(parents=True,exist_ok=True)
    cases=[]
    for seed in SEEDS[args.split]:
        for masked in [False,True]:
            for initial in [0,1]:
                for final in [0,1]:
                    cases.append(scene(seed,initial,final,masked,folder))
        print(seed, "complete",flush=True)
    (OUT/f"{args.split}.json").write_text(json.dumps({"mujoco":mj.__version__,"seeds":list(SEEDS[args.split]),
               "split":args.split,"cases":cases},separators=(",",":"),allow_nan=False)+"\n")
    for masked in [False,True]:
        cohort=[c for c in cases if c["masked"]==masked]
        print(masked,{p:dict(collections.Counter(c["policies"][p]["outcome"] for c in cohort)) for p in POLICIES})


if __name__=="__main__":
    main()
