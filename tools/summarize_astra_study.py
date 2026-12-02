"""Summarize observed Codex token use and rate-card estimates for matched pilot episodes."""
import argparse
import csv
import json
import statistics
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from accounting import estimate_call

RATE_SOURCE = "https://developers.openai.com/api/docs/models/gpt-6.2-astra"
RATE_DATE = "2026-12-02"
RATE_SHORT = {"input": 8, "cached_input": .4, "cache_write": 10, "output": 40}
RATE_LONG = {"input": 16, "cached_input": .8, "cache_write": 20, "output": 60}
LONG_CONTEXT = 272_000


def per_call(raw, *, cached_read_discount=True):
    if raw is None:
        return None
    usage = {k: raw.get(v) for k, v in (
        ("input", "input_tokens"), ("cached_input", "cached_input_tokens"),
        ("cache_write_input", "cache_write_input_tokens"), ("output", "output_tokens"),
    )}
    if usage["input"] is None:
        return None
    rates = RATE_LONG if usage["input"] > LONG_CONTEXT else RATE_SHORT
    if not cached_read_discount:
        rates = {**rates, "cached_input": rates["input"]}
    return estimate_call(usage, rates)


def episode(path, entry):
    result = path / "result.json"
    if not result.exists():
        return None
    outcome = json.loads(result.read_text())
    if outcome["condition"] != entry["condition"] or outcome["key"]["seed"] != entry["seed"]:
        raise ValueError(f"Episode identity mismatch in {path.name}")
    calls = [json.loads(line) for line in (path / "turns.jsonl").read_text().splitlines()]
    if len(calls) != outcome["calls"] or [c["index"] for c in calls] != list(range(1, len(calls)+1)):
        raise ValueError(f"Call ledger mismatch in {path.name}")
    costs = [per_call(call.get("usage")) for call in calls]
    no_discount = [per_call(call.get("usage"), cached_read_discount=False) for call in calls]
    usage_counts = {}
    for name in ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens"):
        values = [(c.get("usage") or {}).get(name) for c in calls]
        usage_counts[name] = sum(values) if all(type(v) is int for v in values) else None
    return {**entry, "outcome": outcome["outcome"], "reason": outcome["reason"], "calls": len(calls),
            "sensor_requests": sum((c.get("action") or {}).get("skill") in OBSERVATIONS for c in calls),
            "usage_receipts": sum(c.get("usage") is not None for c in calls),
            "known_estimated_subtotal_usd": float(sum(cost for cost in costs if cost is not None)) if any(cost is not None for cost in costs) else None,
            "invalid_action_calls": sum("error" in c["result"] for c in calls),
            **usage_counts, "estimated_usd": None if None in costs else float(sum(costs, Decimal(0))),
            "estimated_usd_at_uncached_read_rate": (None if None in no_discount else float(sum(no_discount, Decimal(0)))),
            "local_wall_s": sum(c["local_s"] for c in calls), "model_wall_s": sum(c["wall_s"] for c in calls),
            "simulation_s": outcome["simulation_s"]}


OBSERVATIONS = {"look_left", "look_right", "look_wrist", "measure_depth", "sense_heat", "feel_contact", "listen"}


def aggregate(rows):
    costs = [r["estimated_usd"] for r in rows]
    success = sum(r["outcome"] == "success" for r in rows)
    complete = bool(costs) and None not in costs
    no_discount = [r["estimated_usd_at_uncached_read_rate"] for r in rows]
    return {"episodes": len(rows), "success": success,
            "success_rate": success/len(rows),
            "failed": sum(r["outcome"] == "failed" for r in rows),
            "timeouts": sum(r["outcome"] == "timeout" for r in rows),
            "infrastructure_errors": sum(r["outcome"] == "infrastructure_error" for r in rows),
            "mean_calls": statistics.mean(r["calls"] for r in rows),
            "mean_usd": statistics.mean(costs) if complete else None,
            "mean_usd_at_uncached_read_rate": statistics.mean(no_discount) if None not in no_discount else None,
            "usd_per_success": sum(costs)/success if complete and success else None}


def matched(rows):
    by_seed = defaultdict(dict)
    for r in rows:
        by_seed[r["seed"]][r["condition"]] = r
    pairs = []
    for seed, data in by_seed.items():
        if not {"A", "C"} <= data.keys():
            continue
        a, c = data["A"], data["C"]
        cost_a, cost_c = a["estimated_usd"], c["estimated_usd"]
        ratio = cost_c / cost_a if cost_a and cost_c is not None else None
        cost_a_no_discount = a["estimated_usd_at_uncached_read_rate"]
        cost_c_no_discount = c["estimated_usd_at_uncached_read_rate"]
        no_discount_ratio = cost_c_no_discount / cost_a_no_discount if cost_a_no_discount and cost_c_no_discount is not None else None
        call_ratio = c["calls"] / a["calls"]
        scene = {key: a[key] for key in ("visibility", "spacing", "thermal_profile", "task") if key in a}
        pairs.append({"seed": seed, **scene,
                      "success_A": a["outcome"] == "success", "success_C": c["outcome"] == "success",
                      "call_ratio_C_over_A": call_ratio,
                      "estimate_ratio_C_over_A": ratio,
                      "estimate_ratio_C_over_A_at_uncached_read_rate": no_discount_ratio,
                      "per_call_estimate_ratio_C_over_A": None if ratio is None else ratio / call_ratio})
    return pairs


def turn_rows(folder, rows):
    for row in rows:
        path = folder / f'{row["seed"]}-{row["condition"]}' / "turns.jsonl"
        for line in path.read_text().splitlines():
            call = json.loads(line)
            usage = call.get("usage") or {}
            estimated = per_call(usage)
            action = call.get("action") or {}
            sampling = call["result"].get("sampling", {})
            prompt_path = path.with_name(f"prompt-{call['index']:03d}.json")
            prompt_present = prompt_path.is_file()
            latest_channels = latest_times = history_channels = None
            if prompt_present:
                prompt = json.loads(prompt_path.read_text())
                latest = prompt["latest_observation"].get("sensors", {})
                historical = {
                    channel for turn in prompt["earlier_public_turns"]
                    for channel, sample in turn["observation"].get("sensors", {}).items()
                    if {"attachment", "xyz_N", "nonzero_index_Fx_Fy_Fz_N"}.intersection(sample)
                }
                latest_channels = ",".join(latest)
                latest_times = json.dumps({ch: sample["t_s"] for ch, sample in latest.items()})
                history_channels = ",".join(sorted(historical))
            yield {
                "task": row.get("task", "warm_transfer"), "thermal_profile": row.get("thermal_profile"),
                "seed": row["seed"], "condition": row["condition"], "call": call["index"],
                "skill": action.get("skill"), "failure": call.get("failure"),
                "requested_at_s": action.get("at_s"), "requested_roi_at_least_C": action.get("roi_at_least_C"),
                "requested_heat_detail": action.get("detail"),
                "sample_return_reason": sampling.get("reason"), "local_frames_checked": sampling.get("frames_checked"),
                "motion_or_action_error": "error" in call["result"],
                "saved_prompt_present": prompt_present,
                "sent_latest_channels": latest_channels, "sent_latest_times_s": latest_times,
                "sent_history_payload_channels": history_channels,
                "returned_channels": ",".join(call["result"].get("sensors", {})),
                "sent_image_count": len(call["image_files"]), "retained_turns": call["retained_turns"],
                "simulation_before_s": call["simulation_before_s"],
                "simulation_after_s": call["simulation_after_s"],
                "model_wall_s": call["wall_s"], "local_wall_s": call["local_s"],
                "input_tokens": usage.get("input_tokens"),
                "cached_input_tokens": usage.get("cached_input_tokens"),
                "cache_write_input_tokens": usage.get("cache_write_input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "reasoning_output_tokens": usage.get("reasoning_output_tokens"),
                "estimated_usd": None if estimated is None else float(estimated),
                "prompt_sha256": call["prompt_sha256"],
            }



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.run / "manifest.json").read_text())
    rows = []
    unfinished = []
    for entry in manifest["plan"]:
        case = args.run / f'{entry["seed"]}-{entry["condition"]}'
        row = episode(case, entry)
        if row:
            rows.append(row)
        elif any(case.glob("prompt-*.json")) or (case / "attempts.jsonl").exists() or (case / "turns.jsonl").exists():
            unfinished.append(entry)
    report = {
        "task": manifest.get("task", "warm_transfer"), "heat_timing": manifest.get("heat_timing"),
        "history_media": manifest.get("history_media", "replay"),
        "select_heat_detail": manifest.get("select_heat_detail", False),
        "model": manifest["model"], "reasoning_effort": manifest["reasoning_effort"],
        "backend": manifest["backend"], "engineering": manifest["engineering"],
        "planned_episodes": len(manifest["plan"]), "completed_episodes": len(rows),
        "started_episodes": len(rows) + len(unfinished), "unfinished_episodes": unfinished,
        "unstarted_episodes": len(manifest["plan"]) - len(rows) - len(unfinished),
        "rate_card": {"date": RATE_DATE, "url": RATE_SOURCE, "tier": "standard", "cache_retention": "30m",
                      "short": RATE_SHORT, "long": RATE_LONG, "long_above_input_tokens": LONG_CONTEXT},
        "conditions": {c: aggregate([r for r in rows if r["condition"] == c])
                       for c in sorted({r["condition"] for r in rows})},
        "matched_pairs": matched(rows), "episodes": rows,
    }
    serialized = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    print(serialized, end="")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "summary.json").write_text(serialized)
        for filename, records in (("episodes.csv", rows), ("turns.csv", list(turn_rows(args.run, rows)))):
            if records:
                with (args.out / filename).open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(records[0]))
                    writer.writeheader()
                    writer.writerows(records)


if __name__ == "__main__":
    main()
