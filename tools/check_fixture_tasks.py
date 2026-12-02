"""Oracle geometry controls on development-only scenes; never sent to the language model."""
import argparse
import json
from pathlib import Path
import tempfile

from run_astra_study import Bench, DropperKey, EpisodeKey, Skillbook


def check(task, stratum, seed, gap):
    with tempfile.TemporaryDirectory() as temp:
        if task=="dropper":
            key=DropperKey(seed,*stratum.split("_"))
            bench=Bench(key,Path(temp),task=task,thermal_profile=key.fixture_profile)
        else:
            key=EpisodeKey(seed,*stratum.split("/"),"can")
            bench=Bench(key,Path(temp))
        try:
            controller=Skillbook(bench,"C",task if task=="dropper" else None)
            def move(x,y,z,tilt):
                controller.step(dict(skill="move",xyz_m=[x,y,z],tilt_deg=tilt))
            def grip(gap_mm):
                controller.step(dict(skill="set_grip",gap_mm=gap_mm))
            if task=="dropper":
                x,y=bench.model.body("dropper_fixture").pos[:2]
                move(x,y,.043,-6); grip(21); grip(66); move(x,y,.080,-16)
                controller.step({"skill":"look_left"})
            else:
                target=bench.data.body(bench.mission.warm_body)
                x,y=target.xpos[:2].copy()
                move(x,y,.076,-16); move(x,y,.024,-6); grip(gap)
                move(x,y,.066,-13); move(.200,-.071,.066,-13); move(.200,-.071,.029,-6)
                grip(65); move(.200,-.071,.079,-17)
            return dict(task=task,stratum=stratum,seed=seed,**controller.step({"skill":"finish"}))
        finally:
            bench.camera.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--can-gap",type=float,default=26.)
    args=p.parse_args()
    rows=[]
    for i,scenario in enumerate(("soft_left","soft_right","firm_left","firm_right","labelled/open","labelled/close","thermal_only/open","thermal_only/close")):
        task="can_transfer" if "/" in scenario else "dropper"
        rows.append(check(task,scenario,2026122770+i,args.can_gap))
        print(rows[-1],flush=True)
        args.out.write_text(json.dumps({"can_gap_mm":args.can_gap,"source":"privileged positive controls","rows":rows},indent=2)+"\n")
