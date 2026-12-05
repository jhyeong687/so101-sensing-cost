"""Execute the registered feedback scenes with the user's authenticated ChatGPT CLI."""
import argparse
import fcntl
import hashlib
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path

from run_astra_study import ROOT, write_json
from run_registered_astra import STUDY, registration

RUN = ROOT / "runs/2026-12-05-subscription"


def command(task):
    args = [sys.executable, "-u", str(ROOT / "tools/run_astra_study.py"), "--registered-feedback-study",
            "--out", str(RUN / task), "--task", task, "--condition", "ACE", "--sparse-touch",
            "--history-media", "last_seen", "--image-mode", "native_attachments"]
    if task == "thermal_window":
        args.append("--select-heat-detail")
    return args


def pending(group):
    missing = 0
    for row in group:
        case = RUN / row["task"] / (row["seed"] + "-" + row["arm"])
        if not case.exists():
            missing += 1
            continue
        if missing or not (case / "result.json").exists():
            raise RuntimeError(f"Inspect incomplete or out-of-order episode {case}")
        result = json.loads((case / "result.json").read_bytes())
        if result["outcome"] == "infrastructure_error":
            raise RuntimeError(f"Inspect the saved infrastructure failure in {case}")
    return missing


def run_scene(group):
    task = group[0]["task"]
    count = pending(group)
    if count:
        with (RUN / task / "runner.log").open("a") as log:
            print(f"Starting {task}, seed {group[0]['seed']}, {count} remaining arms", flush=True)
            subprocess.run([*command(task), "--resume", "--max-new-episodes", str(count)],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    if pending(group):
        raise RuntimeError(f"Runner exited before the registered scene completed: {group[0]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--live", action="store_true", help="Send real model requests")
    args = parser.parse_args()
    rows = registration()
    tasks = list(dict.fromkeys(r["task"] for r in rows))
    groups = [(wave, [list(scene) for _, scene in groupby(batch, key=lambda r: r["seed"])])
              for wave, batch in groupby(rows, key=lambda r: r["wave"])]
    for wave, scenes in groups:
        if max(Counter(scene[0]["task"] for scene in scenes).values()) != 1:
            raise ValueError(f"Concurrent scenes would share a task lock in wave {wave}")
    if not args.live:
        print(f"{len(rows)} registered slots, {len(groups)} waves, tasks {', '.join(tasks)}")
        return

    RUN.mkdir(exist_ok=True)
    with (RUN / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = {"backend": "chatgpt_subscription_codex_cli", "cash_api_charge_measured": False,
                    "workers": args.workers, "assignments_sha256":
                        hashlib.sha256((STUDY / "assignments.csv").read_bytes()).hexdigest(),
                    "plan": rows}
        path = RUN / "manifest.json"
        if path.exists() and json.loads(path.read_bytes()) != manifest:
            raise RuntimeError("Existing subscription run has a different protocol")
        write_json(path, manifest)
        for task in tasks:
            if not (RUN / task / "manifest.json").exists():
                subprocess.run([*command(task), "--register-only"], check=True)
        with ThreadPoolExecutor(args.workers) as pool:
            for wave, scenes in groups:
                print(f"Wave {wave}", flush=True)
                list(pool.map(run_scene, scenes))


if __name__ == "__main__":
    main()
