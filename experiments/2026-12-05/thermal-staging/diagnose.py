"""Instrument six already assigned runs on the first late-hot scene, with read-only physical probes."""
import csv
import json
from unittest.mock import patch

import numpy as np
import run_staging as study
from sensors import read_taxels

SEED = 2026165400


def diagnose(row):
    original = study.Bench
    samples = []
    summary = {"strip_cell_contact_steps":0, "gripper_cell_contact_steps":0,
               "min_tip_minus_surface_mm":None, "min_horizontal_distance_mm_when_below":None}

    def attach(*args, **kwargs):
        b = original(*args, **kwargs)
        advance = b.advance
        strip = b.model.body("strip").id
        cell = b.model.body("test_cell").id
        pad_ids = {b.model.geom(s+"_skin").id for s in ["left","right"]}
        def traced(n):
            for _ in range(n):
                advance(1)
                if row["command_s"] is None or b.steps/b.hz < row["command_s"]:
                    continue
                strip_contact = False
                finger_contact = False
                for c in b.data.contact:
                    if c.dist > 0: continue
                    bodies = {int(b.model.geom_bodyid[g]) for g in (c.geom1,c.geom2)}
                    strip_contact |= bodies == {strip,cell}
                    finger_contact |= cell in bodies and bool(pad_ids.intersection((c.geom1,c.geom2)))
                summary["strip_cell_contact_steps"] += int(strip_contact)
                summary["gripper_cell_contact_steps"] += int(finger_contact)
                tip = b.data.site("paper_tip").xpos - b.data.site("water_surface").xpos
                height = float(tip[2]*1000)
                radius = float(np.linalg.norm(tip[:2])*1000)
                old = summary["min_tip_minus_surface_mm"]
                summary["min_tip_minus_surface_mm"] = min(height, old) if old is not None else height
                if height < 0:
                    old = summary["min_horizontal_distance_mm_when_below"]
                    summary["min_horizontal_distance_mm_when_below"] = min(radius,old) if old is not None else radius
                if b.steps % (b.hz//100)==0:
                    load=read_taxels(b.model,b.data)[:,:,2].sum(axis=1)
                    samples.append({"id":row["id"],"position":row["position"],"delay_s":row["delay_s"],
                                    "sim_s":b.steps/b.hz,"tip_clearance_mm":round(height,4),
                                    "tip_radius_mm":round(radius,4),"strip_cup_contact":strip_contact,
                                    "finger_cup_contact":finger_contact,
                                    "left_pad_Fz_N":round(float(load[0]),4),"right_pad_Fz_N":round(float(load[1]),4)})
        b.advance = traced
        return b

    fields = ["id","seed","profile","position","delay_s","monitor_start_s"]
    with patch.object(study,"Bench", attach):
        repeated = study.evaluate({k:row[k] for k in fields})
    assert repeated==row, "Additional read-only probes changed the physics trajectory"
    return {"id":row["id"],"seed":row["seed"],"position":row["position"],
            "delay_s":row["delay_s"],"command_s":row["command_s"],"wet_s":row["first_wet_s"],
            "sample_count":len(samples),**summary},samples


def main():
    rows = [json.loads(s) for s in (study.HERE/"trials.jsonl").read_text().splitlines()]
    selected = [r for r in rows if r["seed"]==SEED]
    assert len(selected)==6
    probes=[]
    summaries=[]
    for r in selected:
        s,p = diagnose(r)
        probes.extend(p)
        summaries.append(s)
    (study.HERE/"contact-audit.json").write_text(json.dumps(summaries,indent=2)+"\n")
    with (study.HERE/"contact-probes.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=probes[0],lineterminator="\n")
        w.writeheader()
        w.writerows(probes)


if __name__=="__main__":
    main()
