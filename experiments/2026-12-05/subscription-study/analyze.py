"""Audit episode outcomes, paired sensing interfaces and observed transport waits."""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from run_registered_astra import registration
from summarize_astra_study import aggregate, episode

CURRENT = ROOT / "runs/2026-12-05-subscription"
PRIOR = ROOT / "runs/wait-study"
TASKS = ("can_transfer", "thermal_window", "warm_transfer", "dropper")


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def call_row(cohort, task, path, call):
    start = datetime.fromisoformat(call["submitted_utc"])
    end = datetime.fromisoformat(call["finished_utc"])
    if end < start or call["wall_s"] < 0:
        raise ValueError("Clock inversion at " + str(path))
    response = call.get("receipt") or {}
    if call.get("usage") is not None and (response.get("usage") != call["usage"] or response.get("type") != "turn.completed"):
        raise ValueError("Inconsistent model receipt at " + str(path))
    codes = call["transport_status_codes"]
    return dict(cohort=cohort, task=task, case=path.name, call=call["index"],
                submitted_utc=call["submitted_utc"], finished_utc=call["finished_utc"],
                received=bool(call.get("usage")), codes=" ".join(codes), http429="429" in codes,
                wall_s=round(call["wall_s"], 4), utc_interval_s=round((end-start).total_seconds(), 4))


def transport(rows):
    waits = [r["wall_s"] for r in rows]
    return {"calls":len(waits), "receipts":sum(r["received"] for r in rows),
            "median_s":median(waits) if waits else None, "max_s":max(waits,default=None),
            "over_300s":sum(x > 300 for x in waits)}


def compare(rows):
    scenes = defaultdict(dict)
    for r in rows:
        scenes[(r["task"], r["seed"])][r["condition"]] = r
    effects = []
    for (task, seed), arms in scenes.items():
        for ref in ("C", "A"):
            if not {"E", ref}.issubset(arms):
                continue
            e, b = arms["E"], arms[ref]
            row = dict(task=task, seed=seed, comparison="E-"+ref,
                       reference_outcome=b["outcome"], endpoint_outcome=e["outcome"])
            for key in ("calls","sensor_requests","estimated_usd","model_wall_s"):
                row[key+"_difference"] = None if e[key] is None or b[key] is None else e[key]-b[key]
            effects.append(row)
    return effects


def incident_calls():
    rows = []
    for ledger in sorted((CURRENT/"transport-incidents").glob("*/incidents.json")):
        for incident in json.loads(ledger.read_bytes()):
            task, case = incident["task"], incident["case"]
            folder = ledger.parent/task/case
            index = incident.get("failed_call", 1)
            turn = lines(folder/"turns.jsonl")[index-1]
            resumed = CURRENT/task/case/"attempts.jsonl"
            if (turn.get("usage") is not None or turn.get("action") is not None
                    or turn["simulation_after_s"] != turn["simulation_before_s"]):
                raise ValueError("Expected an unreceipted request with no robot action")
            if resumed.exists() and lines(resumed)[index-1]["prompt_sha256"] != turn["prompt_sha256"]:
                raise ValueError("Nonidentical retry at " + case)
            row = call_row("routing_incident",task,folder,turn)
            row["prompt_sha256"] = turn["prompt_sha256"]
            row["linked_retry_identical"] = resumed.exists()
            row["preserved_prefix_calls"] = index-1
            rows.append(row)
    return rows


def analyze():
    manifest = json.loads((CURRENT/"manifest.json").read_bytes())
    assignments = registration()
    if assignments != manifest["plan"]:
        raise ValueError("Changed registered assignments")
    rows, calls = [], []
    for item in assignments:
        task = item["task"]
        path = CURRENT/task/(item["seed"]+"-"+item["arm"])
        if not (path/"result.json").is_file():
            continue
        row = episode(path, dict(task=task, seed=int(item["seed"]), condition=item["arm"],
                                 slot=int(item["slot"]), fixture=item["fixture"]))
        turns = lines(path/"turns.jsonl")
        attempts = lines(path/"attempts.jsonl")
        if len(attempts) != len(turns) or any(a["index"] != t["index"] or a["prompt_sha256"] != t["prompt_sha256"]
                                              for a,t in zip(attempts,turns)):
            raise ValueError("Request/response pairing mismatch in " + str(path))
        bundled = [c for c in turns if (c.get("action") or {}).get("observe_after")]
        row["endpoint_requests"] = len(bundled)
        row["endpoint_with_reading"] = sum(not c["result"].get("error") and bool(c["result"].get("sensors")) for c in bundled)
        row["elapsed_utc_s"] = (datetime.fromisoformat(turns[-1]["finished_utc"]) -
                                 datetime.fromisoformat(attempts[0]["submitted_utc"])).total_seconds()
        rows.append(row)
        calls.extend(call_row("registered",task,path,c) for c in turns)
    for task in TASKS:
        for path in sorted((PRIOR/task).glob("*-?")):
            calls.extend(call_row("pilot",task,path,c) for c in lines(path/"turns.jsonl"))
    distributions = {}
    for cohort in ("pilot","registered"):
        group = [r for r in calls if r["cohort"] == cohort]
        distributions[cohort] = {name:transport([r for r in group if flag is None or r["http429"]==flag])
                                for name,flag in (("all",None),("429_marked",True),("unmarked",False))}
    if distributions["pilot"]["all"]["calls"] != 112:
        raise ValueError("Historical pilot mismatch")
    arms = {}
    for arm in "ACE":
        group = [r for r in rows if r["condition"] == arm]
        if group:
            arms[arm] = {**aggregate(group), "terminal_outcomes":dict(Counter(r["outcome"] for r in group)),
                         "total_calls":sum(r["calls"] for r in group), "total_standalone_sensing":sum(r["sensor_requests"] for r in group),
                         "endpoint_with_reading":sum(r["endpoint_with_reading"] for r in group),
                         "input":sum(r["input_tokens"] for r in group) if all(r["input_tokens"] is not None for r in group) else None,
                         "output":sum(r["output_tokens"] for r in group) if all(r["output_tokens"] is not None for r in group) else None}
    interruptions = incident_calls()
    for arm, group in arms.items():
        group["unreceipted_routing_attempts"] = sum(r["case"].endswith("-"+arm) for r in interruptions)
        group["all_attempt_usage_known"] = not group["unreceipted_routing_attempts"] and all(
            r["estimated_usd"] is not None for r in rows if r["condition"] == arm)
    return rows,calls,compare(rows),dict(routing_failures=interruptions,assigned=len(assignments),terminal=len(rows),conditions=arms,
           receipt_source=manifest["backend"], latency_scope="calls in terminal episodes, including successful turns with retry diagnostics",
           latencies=distributions, cash_charge_measured=False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--save",action="store_true",help="Write final data after all assignments terminate")
    args = cli.parse_args()
    rows,calls,pairs,summary = analyze()
    print(json.dumps(summary,indent=2))
    if args.save:
        if summary["terminal"] != summary["assigned"] or len(pairs)!=32:
            raise SystemExit("Incomplete registered cohort")
        for name, data in (("episodes",rows),("call-latency",calls),("matched-effects",pairs)):
            write_csv(HERE/(name+".csv"),data)
        if summary["routing_failures"]:
            write_csv(HERE/"routing-incidents.csv",summary["routing_failures"])
        (HERE/"results.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n")
