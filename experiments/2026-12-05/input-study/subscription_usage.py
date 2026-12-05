"""Measure the registered sensor contrasts using completed subscription turn receipts."""
import argparse
import base64
import csv
import fcntl
import hashlib
import json
import sys
import tempfile
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from calibrate import HERE, ROOT, VARIANTS, schedule

sys.path.insert(0, str(ROOT / "tools"))
from run_astra_study import write_json
from subscription_probe import policy
from summarize_astra_study import per_call

INSTRUCTION = ("This is a sensor transport calibration. The user message is a recorded input. "
               "Return the acknowledgment in the schema for every input.")
SCHEMA = {"type": "object", "properties": {"ack": {"type": "string", "enum": ["received"]}},
          "required": ["ack"], "additionalProperties": False}
RUN = ROOT / "runs/2026-12-05-subscription-inputs"


def read_rows():
    return [json.loads(path.read_bytes()) for path in sorted(RUN.glob("trial-*/result.json"))]


def summarize(rows):
    grouped = defaultdict(dict)
    for r in rows:
        grouped[(r["source_case"], r["call"])][r["variant"]] = r
    deltas = []
    for group in grouped.values():
        if set(group) != set(VARIANTS) or not all(r["valid"] for r in group.values()):
            continue
        baseline = group["empty"]
        for variant, r in group.items():
            if r["control_sha256"] != baseline["control_sha256"]:
                raise ValueError("Unmatched source context")
            deltas.append(dict(task=r["task"], phase=r["phase"], variant=variant,
                          delta_input_tokens=r["usage"]["input_tokens"]-baseline["usage"]["input_tokens"],
                          delta_wall_s=r["wall_s"]-baseline["wall_s"],
                          delta_output_tokens=r["usage"]["output_tokens"]-baseline["usage"]["output_tokens"]))
    return {"backend": "chatgpt_subscription_codex_cli", "clock": "whole CLI invocation, seconds",
            "attempted": len(rows), "valid_receipts": sum(r["valid"] for r in rows),
            "complete_paired_contexts": len(deltas)//len(VARIANTS),
            "median_delta_input_tokens": {v: median(vals) for v in VARIANTS
                if (vals := [r["delta_input_tokens"] for r in deltas if r["variant"] == v])},
            "paired_observations": deltas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    trials, _ = schedule()
    with (HERE / "counter-schedule.csv").open() as f:
        if list(csv.DictReader(f)) != [{k:str(v) for k,v in r.items()} for r,_ in trials]:
            raise ValueError("Frozen calibration schedule differs")
    if not args.live:
        print(len(trials), "prepared. Completed", len(read_rows()))
        return
    RUN.mkdir(exist_ok=True)
    with (RUN / "run.lock").open("a") as lock, tempfile.TemporaryDirectory(prefix="astra-controller-") as td:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        work = Path(td)
        agent = policy(work, INSTRUCTION, SCHEMA)
        manifest = {"backend":"chatgpt_subscription_codex_cli","model":"gpt-6.2-astra","reasoning_effort":"xhigh",
                    "cli_version":subprocess.check_output(["codex","--version"],text=True).strip(),
                    "instructions":INSTRUCTION,"response_schema":SCHEMA,"schema_sha256":agent.schema_sha256,
                    "counter_schedule_sha256":hashlib.sha256((HERE/"counter-schedule.csv").read_bytes()).hexdigest()}
        manifest_file = RUN / "manifest.json"
        if manifest_file.exists() and json.loads(manifest_file.read_bytes()) != manifest:
            raise ValueError("The measurement configuration changed")
        write_json(manifest_file,manifest)
        for row, request in trials:
            trial = RUN / f"trial-{row['order']:03d}"
            saved = trial / "result.json"
            if saved.exists():
                previous = json.loads(saved.read_bytes())
                if previous["request_sha256"] != row["request_sha256"] or not previous["valid"]:
                    raise ValueError(f"Review saved trial {trial.name}")
                continue
            trial.mkdir()
            content = request["input"][0]["content"]
            images = []
            for n, part in enumerate(content[1:], 1):
                path = work / f"reading-{n}.png"
                path.write_bytes(base64.b64decode(part["image_url"].split(",",1)[1],validate=True))
                images.append(path)
            submitted = {**row, "cli_prompt_sha256":hashlib.sha256(content[0]["text"].encode()).hexdigest(),
                         "image_sha256":[hashlib.sha256(p.read_bytes()).hexdigest() for p in images],
                         "submitted_utc":datetime.now(timezone.utc).isoformat()}
            write_json(trial / "attempt.json", submitted)
            reply = agent.decide(content[0]["text"], images)
            usage = reply.get("usage") or {}
            valid = (reply.get("action") == {"ack":"received"} and reply.get("receipt",{}).get("type") == "turn.completed"
                     and reply["receipt"]["usage"] == usage and type(usage.get("input_tokens")) is int
                     and type(usage.get("output_tokens")) is int and "failure" not in reply)
            cost = per_call(usage) if valid else None
            write_json(saved, {**submitted, **reply, "valid": valid, "api_rate_estimate_usd": None if cost is None else str(cost)})
            print(f"{row['order']}/{len(trials)} {row['variant']} valid={valid}", flush=True)
            if not valid:
                raise RuntimeError(f"Review the provider response in {trial.name}")
        write_json(RUN / "summary.json", summarize(read_rows()))


if __name__ == "__main__":
    main()
