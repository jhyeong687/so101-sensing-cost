"""Retain pre-action routing failures before reissuing an identical assigned first decision."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path

from run_subscription_feedback import RUN
from run_astra_study import write_json


def inspect(folder):
    outcome = json.loads((folder/"result.json").read_bytes())
    if outcome["outcome"] != "infrastructure_error":
        return None
    turns = [json.loads(l) for l in (folder/"turns.jsonl").read_bytes().splitlines()]
    attempts = [json.loads(l) for l in (folder/"attempts.jsonl").read_bytes().splitlines()]
    if len(turns) != 1 or len(attempts) != 1:
        raise ValueError("Partial or repeated episode requires separate review: " + str(folder))
    turn = turns[0]
    if not (outcome["simulation_s"] == 0 and outcome["calls"] == 1 and turn["index"] == 1
            and turn["simulation_before_s"] == turn["simulation_after_s"]
            and turn.get("usage") is None and turn.get("receipt") is None
            and turn.get("action") is None and turn.get("failure") == "model_runner_failed"
            and "workspace routing discovery" in json.dumps(turn.get("messages",[]))
            and attempts[0]["prompt_sha256"] == turn["prompt_sha256"]):
        raise ValueError("Failure is outside the pre-action routing case: " + str(folder))
    return dict(task=folder.parent.name,case=folder.name,submitted_utc=turn["submitted_utc"],
                finished_utc=turn["finished_utc"],wall_s=turn["wall_s"],prompt_sha256=turn["prompt_sha256"],
                receipt=None,action=None,provider_charge=None,
                original_files_sha256={p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                                       for p in sorted(folder.rglob("*")) if p.is_file()})


def preserve_films(directory, rows):
    for row in rows:
        for label, root in (("films",RUN/"films"),("web",RUN.parents[1]/"docs/sensing-feedback/executions")):
            source=root/row["task"]/row["case"]
            record=source/"record.json"
            if not record.exists():
                continue
            expected=row["original_files_sha256"]["turns.jsonl"]
            if json.loads(record.read_bytes())["source_sha256"]["turns.jsonl"] != expected:
                continue
            target=directory/"archived-media"/label/row["task"]/row["case"]
            target.parent.mkdir(parents=True,exist_ok=True)
            source.rename(target)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preserve",action="store_true")
    args=parser.parse_args()
    with (RUN/"run.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        batch=[]
        for result in sorted(RUN.glob("*/20*-?/result.json")):
            folder=result.parent
            checked=inspect(folder)
            if checked is not None:
                batch.append((folder,checked))
        print("Zero-action routing failures eligible for exact restart:",len(batch))
        if args.preserve and batch:
            directory=RUN/"transport-incidents"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            directory.mkdir(parents=True,exist_ok=False)
            write_json(directory/"incidents.json",[r for _,r in batch])
            for folder,row in batch:
                target=directory/row["task"]/row["case"]
                target.parent.mkdir(exist_ok=True)
                folder.rename(target)
                for filename,digest in row["original_files_sha256"].items():
                    if hashlib.sha256((target/filename).read_bytes()).hexdigest()!=digest:
                        raise IOError("Failed to preserve original " + filename)
            preserve_films(directory,[r for _,r in batch])
            print(directory)


if __name__=="__main__":
    main()
