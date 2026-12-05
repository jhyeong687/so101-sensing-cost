"""Replay one terminal case and independently inspect the actual scene at last response."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import tempfile

import numpy as np

from run_astra_study import Bench, DropperKey, EpisodeKey, ThermalKey, Skillbook


def replay_settings(case, outcome):
    legacy = case.parent / "manifest.json"
    if legacy.is_file():
        return json.loads(legacy.read_text())
    from run_registered_astra import episode_key
    manifest = json.loads((case.parents[1] / "manifest.json").read_text())
    if manifest.get("backend") != "direct_responses":
        raise ValueError(f"Unrecognized run manifest for {case}")
    task = case.parent.name
    matched = [row for row in manifest["plan"] if row["task"] == task and
               f"{row['seed']}-{row['arm']}" == case.name]
    if (len(matched) != 1 or matched[0]["arm"] != outcome["condition"]
            or asdict(episode_key(matched[0])) != outcome["key"]):
        raise ValueError(f"Episode and registration differ: {case.name}")
    return {"task": task, "heat_timing": "event", "select_heat_detail": task == "thermal_window"}


def check(case, recorder=None):
    outcome=json.loads((case/"result.json").read_text())
    spec=replay_settings(case, outcome)
    task=spec["task"]
    values=outcome["key"]
    key=(ThermalKey(**values) if task=="thermal_window" else
         DropperKey(**values) if task=="dropper" else EpisodeKey(**values))
    lab=getattr(key,"task",None)
    profile=getattr(key,"fixture_profile",getattr(key,"thermal_profile","warming"))
    with tempfile.TemporaryDirectory() as folder:
        bench=Bench(key,Path(folder),task=lab,thermal_profile=profile)
        try:
            book=Skillbook(bench,outcome["condition"],lab,spec.get("heat_timing"),spec.get("select_heat_detail",False))
            book.greeting()
            if recorder is not None:
                recorder.attach(bench)
            consequence=None
            replayed=0
            received_rgb_after_landing=False
            for line in (case/"turns.jsonl").read_text().splitlines():
                turn=json.loads(line)
                assert abs(bench.data.time-turn["simulation_before_s"])<1e-5
                if recorder is not None:
                    recorder.decision(turn)
                if turn.get("action") and not turn.get("failure"):
                    try:
                        consequence=book.step(turn["action"])
                    except (ValueError,KeyError,TypeError) as e:
                        assert str(e)==turn["result"]["error"]
                        consequence={"error":str(e)}
                    else:
                        assert "error" not in turn["result"]
                        for side in ("touch_left", "touch_right"):
                            if side in consequence.get("sensors", {}):
                                np.testing.assert_allclose(consequence["sensors"][side]["xyz_N"],
                                                           turn["result"]["sensors"][side]["xyz_N"], atol=1e-6)
                        if "ee_m" in consequence:
                            np.testing.assert_allclose(consequence["ee_m"],turn["result"]["ee_m"],atol=1e-5)
                        if task=="dropper" and bench.lab.landed is not None and set(consequence.get("sensors",{})) & {"rgb_left","rgb_right","wrist_rgb"}:
                            received_rgb_after_landing=True
                    replayed+=1
                assert abs(bench.data.time-turn["simulation_after_s"])<1e-5
            state=bench.execute({"op":"finish"})
            if consequence and consequence.get("terminal") and outcome["reason"]!="gave_up":
                assert state["success"]==(outcome["outcome"]=="success")
            detail={}
            if lab=="dropper":
                detail=dict(release_s=bench.lab.released,landed_s=bench.lab.landed,
                            button_travel_mm=bench.lab.travel_mm,post_landing_rgb_available=received_rgb_after_landing)
            elif lab=="thermal_window":
                crossed, wet = bench.lab.first_crossing_s, bench.lab.first_wet_s
                detail=dict(true_first_crossing_s=crossed, first_wet_s=wet,
                            crossing_to_first_wet_s=wet-crossed if wet is not None and crossed is not None else None,
                            simulated_surface_C_at_first_wet=bench.lab.celsius(wet) if wet is not None else None,
                            longest_dip_s=bench.lab.longest_dip_s)
            else:
                detail=dict(target_center_m=bench.data.body(bench.mission.warm_body).xpos.tolist(),
                            distractor_center_m=bench.data.body(f"canister_{3-bench.mission.warm_index}").xpos.tolist())
            return dict(case=case.name,task=task,recorded_outcome=outcome["outcome"],recorded_reason=outcome["reason"],
                        replayed_actions=replayed,final_sim_s=round(bench.data.time,6),
                        hypothetical_finish=state["success"],hypothetical_reason=state["reason"],diagnostics=detail)
        finally:
            bench.camera.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",type=Path);p.add_argument("--out",type=Path)
    args=p.parse_args()
    report=json.dumps(check(args.case),indent=2,allow_nan=False)
    if args.out: args.out.write_text(report+"\n")
    print(report)
