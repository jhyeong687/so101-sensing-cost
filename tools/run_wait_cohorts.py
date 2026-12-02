"""Run one registered episode at a time per worker, rotating across the four tasks."""
import argparse
import fcntl
import json
import subprocess
import sys
import time
from datetime import datetime,timezone
from pathlib import Path

from study_scope import active_plan

ROOT=Path(__file__).resolve().parents[1]
TASKS=("warm_transfer","thermal_window","dropper","can_transfer")

def entered(folder):
    plan=json.loads((folder/"manifest.json").read_text())
    assert plan["decision_timeout_s"] is None
    plan["plan"] = active_plan(folder, plan)
    return sum((folder/f"{r['seed']}-{r['condition']}"/"result.json").exists() for r in plan["plan"]),plan

def args_for(path,spec):
    args=[sys.executable,"-u","tools/run_astra_study.py","--resume","--max-new-episodes","1",
          "--out",str(path),"--seed-start",str(spec["plan"][0]["seed"]),
          "--task",spec["task"],"--condition","AC","--history-media","last_seen",
          "--image-mode","native_attachments","--sparse-touch","--decision-timeout","0"]
    if spec["task"]=="thermal_window":args+=["--heat-timing","event","--select-heat-detail"]
    return args

def log(*msg):
    print(datetime.now(timezone.utc).isoformat(timespec="seconds"),*msg,flush=True)

def run(folder,limit):
    procs={}
    ready_at=0.
    under_test=False
    with (folder/"cohorts.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while True:
            for name,proc in list(procs.items()):
                code=proc.poll()
                if code is None:continue
                del procs[name]
                if code not in (0,2):raise RuntimeError(f"{name} runner exited {code}; inspect its output before resuming")
                if code==2:
                    # Protect the remaining sample from an active service outage.
                    log("Explicit transport failure",name,"requiring an unscored healthy response")
                    under_test=True
                    ready_at=time.monotonic()+60
                else:log("Terminal",name)
            slots=[]
            busy=set(procs)
            for ix,name in enumerate(TASKS):
                path=folder/name
                closed,spec=entered(path)
                if name not in busy:
                    with (path/"run.lock").open("a") as worker_lock:
                        try:
                            fcntl.flock(worker_lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
                        except BlockingIOError:
                            busy.add(name)
                if closed<len(spec["plan"]) and name not in busy:
                    slots.append((closed,ix,path,spec))
            if not slots and not busy:log("All assignments closed");return
            if under_test and time.monotonic()>=ready_at and not busy:
                from run_astra_study import Astra
                import tempfile
                with tempfile.TemporaryDirectory(prefix="astra-transport-check-") as temp:
                    agent=Astra(Path(temp),0)
                    health=agent.decide("Transport diagnostic only. Respond with the finish skill.",[])
                with (folder/"unscored-diagnostics.jsonl").open("a") as f:
                    f.write(json.dumps({k:v for k,v in health.items() if k in ("finished_utc","wall_s","usage","failure","transport_status_codes")})+"\n")
                under_test=not bool(health.get("usage") and health.get("action"))
                ready_at=time.monotonic()+(300 if under_test else 0)
                log("Service check", "waiting" if under_test else "ready")
            if slots and not under_test and len(busy)<limit:
                _,_,path,spec=min(slots)
                with (path/"runner.log").open("a") as sink:
                    proc=subprocess.Popen(args_for(path,spec),cwd=ROOT,stdout=sink,stderr=subprocess.STDOUT)
                procs[path.name]=proc
                log("Launched",path.name,"pid",proc.pid)
            time.sleep(4)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path);p.add_argument("--workers",type=int,choices=range(1,len(TASKS)+1),default=2)
    a=p.parse_args();run(a.folder.resolve(),a.workers)
