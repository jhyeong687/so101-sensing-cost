"""Reconcile decision counts, quoted costs and observation history for the closed four-pair pilot."""
import csv
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from observation_exposure import exposure
from summarize_astra_study import per_call

DATA = Path(__file__).resolve().parents[1] / "experiments/2026-12-02/data"


def analyze_case(archive, episode):
    case = episode["seed"] + "-" + episode["condition"]
    turns = [json.loads(line) for line in archive.read(case + "/turns.jsonl").splitlines()]
    if [t["index"] for t in turns] != list(range(1, int(episode["calls"]) + 1)):
        raise ValueError(f"{case}: incomplete decision ledger")
    stats = dict(observe_calls=0, other_calls=0, observe_usd=Decimal(0), other_usd=Decimal(0),
                 with_raw_history=0, history_only=0, new_latest=0, repeated_latest=0,
                 without_raw_sensors=0, rejected_calls=0, rejected_with_facts=0, rejected_ik=0)
    seen = set()
    for turn in turns:
        index = turn["index"]
        packet = json.loads(archive.read(f"{case}/prompt-{index:03d}.json"))
        wire = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()
        if hashlib.sha256(wire).hexdigest() != turn["prompt_sha256"]:
            raise ValueError(f"{case}/{index}: prompt digest mismatch")
        receipt = turn["receipt"]
        if receipt["type"] != "turn.completed" or receipt["usage"] != turn["usage"]:
            raise ValueError(f"{case}/{index}: missing or inconsistent usage")
        action = turn["action"]
        group = "observe" if action["skill"] in packet["mission"]["commands"]["observations"] else "other"
        stats[group + "_calls"] += 1
        stats[group + "_usd"] += per_call(receipt["usage"])
        slots = exposure(packet, seen)
        has_new = bool(slots["new_sample_times_s"])
        repeated = bool(slots["repeated_sample_times_s"])
        history = bool(slots["history_raw_times_s"])
        stats["new_latest"] += has_new
        stats["repeated_latest"] += repeated
        stats["with_raw_history"] += history
        stats["history_only"] += history and not (has_new or repeated)
        stats["without_raw_sensors"] += not (has_new or repeated or history)
        error = turn["result"].get("error", "")
        stats["rejected_calls"] += bool(error)
        stats["rejected_with_facts"] += (error == "Combine no other skill or parameters with this request"
                                          and "valid_facts" in action)
        stats["rejected_ik"] += error.startswith("IK target outside tolerance")
    if (stats["observe_calls"] != int(episode["sensor_requests"]) or
            stats["rejected_calls"] != int(episode["invalid_action_calls"]) or
            stats["observe_usd"] + stats["other_usd"] != Decimal(episode["estimated_usd"])):
        raise ValueError(f"{case}: totals disagree with the terminal episode")
    return {"task": episode["task"], "seed": episode["seed"], "condition": episode["condition"], **stats}


def main():
    scope = json.loads((DATA / "presentation-scope.json").read_text())["task_pairs"]
    rows = []
    for task, spec in scope.items():
        folder = DATA / "agents" / task
        with (folder / "transport-episodes.csv").open() as stream, ZipFile(folder / "evidence.zip") as archive:
            episodes = [ep for ep in csv.DictReader(stream) if int(ep["seed"]) == spec["seed"]]
            if sorted(ep["condition"] for ep in episodes) != ["A", "C"]:
                raise ValueError(f"{task}: expected one terminal episode in each arm")
            for ep in sorted(episodes, key=lambda e: e["condition"]):
                rows.append(analyze_case(archive, {**ep, "task": task}))
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
