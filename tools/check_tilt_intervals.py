"""Paired development test of explicit wrist tolerance versus following an IK suggestion."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import tempfile

import numpy as np
from run_astra_study import Bench,DropperKey,EpisodeKey,ThermalKey,Skillbook,BoundedTiltSkillbook
from lab_tasks import PULSE_PROFILES


def perform(bench,task,arm):
    book=(BoundedTiltSkillbook if arm=="interval" else Skillbook)(bench,"C",task if task in ("dropper","thermal_window") else None)
    book.greeting()
    calls=[]
    def step(cmd):
        before=float(bench.data.time)
        try: out=book.step(cmd)
        except ValueError as e:
            calls.append(dict(cmd=cmd,t0=before,t1=float(bench.data.time),error=str(e)))
            raise
        calls.append(dict(cmd=cmd,t0=before,t1=float(bench.data.time),applied_tilt_deg=out.get("applied_tilt_deg")))
        return out
    def move(x,y,z,tilt=None):
        cmd=dict(skill="move",xyz_m=[float(x),float(y),float(z)],tilt_deg=tilt if tilt is not None else 0.)
        if tilt is not None:return step(cmd)
        if arm=="interval":return step({**cmd,"tilt_range_deg":[-20.,5.]})
        try:return step(cmd)
        except ValueError as e:
            suggestion=re.search(r"reachable at tilt_deg=([-\d.]+)\. Arm stationary",str(e))
            if not suggestion:raise
            angle=float(suggestion[1])
            if not -20<=angle<=5:raise
            assert calls[-1]["t0"]==calls[-1]["t1"]
            return step({**cmd,"tilt_deg":angle})
    def grip(width):step(dict(skill="set_grip",gap_mm=width))
    try:
        if task=="dropper":
            x,y=bench.model.body("dropper_fixture").pos[:2]
            move(x,y,.080);move(x,y,.043,-6);grip(21);grip(66);move(x,y,.080)
            step(dict(skill="look_left"))
        elif task=="thermal_window":
            heat=step(dict(skill="sense_heat",at_s=12,roi_at_least_C=34))["sensors"]["thermal"]
            if heat["cup_surface_roi_median_C"]>=34.:
                move(.190,.046,.025,-4);grip(15);move(.190,.046,.062);move(.204,-.029,.063)
                move(.204,-.029,.021,-4)
                for _ in range(3):step(dict(skill="feel_contact"))
                move(.204,-.029,.063)
        else:
            x,y=bench.data.body(bench.mission.warm_body).xpos[:2].copy()
            can=task=="can_transfer"
            grasp,carry,place,end=(.024,.066,.029,.079) if can else (.008,.051,.012,.064)
            move(x,y,.075);move(x,y,grasp,-6 if can else -4);grip(28 if can else 21)
            move(x,y,carry);move(.200,-.071,carry);move(.200,-.071,place,-6 if can else -4)
            grip(65 if can else 55);move(.200,-.071,end)
        grade=step(dict(skill="finish"))
    except ValueError as exc:grade=dict(success=False,reason=str(exc))
    state=hashlib.sha256(bench.data.qpos.tobytes()+bench.data.qvel.tobytes()+bench.data.ctrl.tobytes()).hexdigest()
    return dict(arm=arm,success=grade["success"],reason=grade["reason"],calls=len(calls),
                rejected_calls=sum("error" in r for r in calls),sim_s=round(bench.data.time,6),
                final_physics_sha256=state,actions=calls)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as tmp,args.out.open("x") as f:
        for i,task in enumerate(("warm_transfer","can_transfer","dropper","thermal_window")):
            for j in range(8):
                seed=2026141000+i*100+j
                if task=="thermal_window":key=ThermalKey(seed,PULSE_PROFILES[j//2])
                elif task=="dropper":key=DropperKey(seed,("soft","firm")[j//4],("left","right")[(j//2)%2])
                else:key=EpisodeKey(seed,("labelled","thermal_only")[j//4],("open","close")[(j//2)%2],"can" if i else "fixture")
                for arm in (("advisory","interval") if j%2==0 else ("interval","advisory")):
                    lab=getattr(key,"task",None)
                    bench=Bench(key,Path(tmp),task=lab,thermal_profile=getattr(key,"fixture_profile",getattr(key,"thermal_profile","warming")))
                    try:record=perform(bench,task,arm)
                    finally:bench.camera.close()
                    f.write(json.dumps(dict(seed=seed,task=task,model_calls=0,**record),allow_nan=False)+"\n");f.flush()
            print(task,flush=True)

if __name__=="__main__":main()
