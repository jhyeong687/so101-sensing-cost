"""At the first eligible rejection, test whether returning the requested sensors changes recovery."""
import argparse
import fcntl
import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from analyze import CURRENT, ROOT, lines, registration
from run_astra_study import Astra, Bench, OBSERVATIONS, Skillbook, prompt_payload, write_json
from run_registered_astra import episode_key

RUN=ROOT/"runs/2026-12-05-stationary-feedback"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def compact(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def physical_signature(bench):
    state = hashlib.sha256()
    for value in ([bench.data.time, bench.thermal_t, bench.steps, bench.seq], bench.data.qpos,
                  bench.data.qvel, bench.data.ctrl, bench.model.qpos_spring, bench.last_thermal, bench.ring):
        state.update(np.ascontiguousarray(value).tobytes())
    return state.hexdigest()


def replay_to_rejection(bench, book, turns):
    book.greeting()
    for turn in turns:
        if abs(bench.data.time-turn["simulation_before_s"])>1e-6:
            raise ValueError("Prefix clock disagreement")
        try:
            result=book.step(turn["action"])
        except ValueError as error:
            if turn["result"].get("error")!=str(error):raise
        else:
            if "error" in turn["result"]:raise ValueError("Rejected prefix action unexpectedly executed")
            if "ee_m" in result:
                np.testing.assert_allclose(result["ee_m"],turn["result"]["ee_m"],atol=1e-5)
        if abs(bench.data.time-turn["simulation_after_s"])>1e-6:
            raise ValueError("Prefix did not reproduce")


def first_eligible(turns):
    return next((i for i,t in enumerate(turns[:-1]) if (t.get("action") or {}).get("skill")=="move"
                 and t["action"].get("observe_after") and t["result"].get("error","").startswith("IK target")
                 and not t["result"].get("sensors") and t["simulation_before_s"]==t["simulation_after_s"]),None)


def evaluate(item, folder, mode, live, directory):
    task,case=item["task"],item["seed"]+"-E"
    source=CURRENT/task/case
    turns=lines(source/"turns.jsonl")
    idx=first_eligible(turns)
    if idx is None: return dict(case=case,task=task,status="no_eligible_rejection")
    denial,following=turns[idx:idx+2]
    key=episode_key(item)
    lab=getattr(key,"task",None)
    bench=Bench(key,directory,task=lab,thermal_profile=getattr(key,"thermal_profile","warming"))
    try:
        book=Skillbook(bench,"E",lab,"event",task=="thermal_window")
        replay_to_rejection(bench,book,turns[:idx+1])
        state=physical_signature(bench)
        packet=json.loads((source/f"prompt-{following['index']:03d}.json").read_bytes())
        assert digest(compact(packet).encode())==following["prompt_sha256"]
        images=[source/p for p in following["image_files"]]
        assert [digest(p.read_bytes()) for p in images]==following["image_sha256"]
        current=packet["latest_observation"]
        assert current["error"]==denial["result"]["error"] and not current["sensors"]
        if mode=="stationary":
            channels=[ch for s in dict.fromkeys(denial["action"]["observe_after"]) for ch in OBSERVATIONS[s]]
            raw=bench.packet(channels)
            text,extra=prompt_payload({},[],{"sensors":raw},sparse_touch=True)
            additions=json.loads(text)["latest_observation"]["sensors"]
            for sample in additions.values():
                if "attachment" in sample:sample["attachment"]+=len(images)
            current["sensors"]=additions
            images.extend(extra)
        if physical_signature(bench)!=state:raise ValueError("Sampling changed the intervention state")
        before=bench.robot_state()
        prompt=compact(packet)
        record=dict(case=case,task=task,mode=mode,rejection_call=denial["index"],state_sha256=state,
                    prompt_sha256=digest(prompt.encode()),image_sha256=[digest(p.read_bytes()) for p in images],
                    original_next_prompt_sha256=following["prompt_sha256"],added_channels=list(current["sensors"]))
        if not live:return record
        step=folder/mode
        step.mkdir(parents=True,exist_ok=True)
        attempt,receipt=step/"attempt.json",step/"response.json"
        if attempt.exists():
            saved=json.loads(attempt.read_bytes())
            if not receipt.exists() or any(saved[k]!=v for k,v in record.items()):
                raise RuntimeError("Interrupted or inconsistent submission: "+str(step))
            reply=json.loads(receipt.read_bytes())
        else:
            (step/"prompt.json").write_text(prompt)
            for i,p in enumerate(images,1):shutil.copyfile(p,step/f"input-{i:02d}.png")
            write_json(attempt,{**record,"submitted_utc":datetime.now(timezone.utc).isoformat()})
            with tempfile.TemporaryDirectory(prefix="astra-controller-") as policy_dir:
                agent=Astra(Path(policy_dir),0,task,"event",task=="thermal_window","E")
                reply=agent.decide(prompt,images)
            write_json(receipt,reply)
        if reply.get("failure") or not reply.get("action") or not reply.get("usage") or reply["usage"]!=reply["receipt"]["usage"]:
            raise RuntimeError("Unverified response in "+str(step))
        action=reply["action"]
        try:result=book.step(action)
        except (ValueError,KeyError,TypeError) as error:result={"error":str(error)}
        after=bench.robot_state()
        delta=1000*float(np.linalg.norm(np.array(after["ee_m"])-before["ee_m"]))
        jaw=abs(after["gripper_gap_mm"]-before["gripper_gap_mm"])
        progress=(action["skill"] in {"move","set_grip"} and "error" not in result and max(delta,jaw)>=1)
        record.update(status="executed",skill=action["skill"],accepted="error" not in result,
                      tcp_change_mm=delta,gap_change_mm=jaw,physical_progress=progress,
                      final_success=result.get("success"),error=result.get("error"),before=before,after=after,
                      model_wall_s=reply["wall_s"],usage=reply["usage"])
        write_json(step/"physical-outcome.json",record)
        return record
    finally:
        bench.camera.close()


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live",action="store_true")
    cli.add_argument("--checkout",action="store_true",help="Reconstruct discovery inputs only without model calls")
    args=cli.parse_args()
    if args.checkout and args.live:cli.error("Commissioning has no model calls")
    plan=[item for item in registration() if item["arm"]=="E" and
          ((item["wave"]=="1" and item["task"]=="thermal_window") if args.checkout else int(item["wave"])>=3)]
    if not args.live and not args.checkout:
        print(len(plan),"held-back scenes scheduled");return
    if args.live:
        if any(not (CURRENT/r["task"]/(r["seed"]+"-"+r["arm"])/"result.json").is_file() for r in registration()):
            raise SystemExit("Full-task cohort pending")
    RUN.mkdir(exist_ok=True)
    rows=[]
    with (RUN/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for i,item in enumerate(plan):
            modes=["as_recorded","stationary"] if i%2==0 else ["stationary","as_recorded"]
            pair=[]
            for mode in modes:
                with tempfile.TemporaryDirectory() as simdir:
                    row=evaluate(item,RUN/item["seed"],mode,args.live,Path(simdir))
                pair.append(row)
                if row.get("status")=="no_eligible_rejection":break
            if len(pair)==2 and pair[0]["state_sha256"]!=pair[1]["state_sha256"]:
                raise ValueError("Branch state mismatch")
            rows.extend(pair)
            print(item["seed"],[(r.get("status"),r.get("added_channels"),r.get("skill")) for r in pair],flush=True)
        if args.live:write_json(RUN/"results.json",rows)


if __name__=="__main__":
    main()
