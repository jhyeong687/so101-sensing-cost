"""Trace a development request through its usage receipt, action and measured MuJoCo state."""
import argparse
import json
from math import dist
from pathlib import Path

from run_astra_study import MODEL, write_json


def calibration(case, backend):
    turns = [json.loads(line) for line in (case / "turns.jsonl").read_text().splitlines()]
    calls = []
    for turn in turns:
        index = turn["index"]
        prompt = json.loads((case / f"prompt-{index:03d}.json").read_bytes())
        observation = prompt["latest_observation"]
        before = observation.get("robot", observation)
        result = turn["result"]
        after = result.get("robot", result)
        action = turn.get("action") or {}
        receipt = turn.get("receipt") or {}
        usage = turn.get("usage") or {}
        receipt_ok = all(type(usage.get(k)) is int and usage[k] > 0 for k in ("input_tokens", "output_tokens"))
        if backend == "direct_responses":
            from audit_astra_packets import direct_usage
            receipt_ok = bool(receipt_ok and turn.get("request_id") and turn.get("response_id")
                              and receipt.get("type") == "response" and turn.get("rate_card_usd") is not None
                              and receipt.get("usage") and direct_usage(receipt) == usage)
        elif backend == "chatgpt_subscription_codex_cli":
            receipt_ok = receipt_ok and receipt.get("type") == "turn.completed" and receipt.get("usage") == usage
        else:
            raise ValueError(f"Unknown transport {backend}")
        if action and {k: v for k, v in json.loads(turn["response"]).items() if v is not None} != action:
            raise ValueError(f"Saved action differs from the model output on turn {index}")
        motion = None
        skill = action.get("skill")
        if skill in ("move", "set_grip") and "error" not in result and "failure" not in turn:
            if before["sim_t_s"] != turn["simulation_before_s"] or after["sim_t_s"] != turn["simulation_after_s"]:
                raise ValueError(f"Proprioception and physics clock differ on turn {index}")
            if skill == "move":
                target = action["xyz_m"]
                progressed = dist(target, after["ee_m"]) < dist(target, before["ee_m"])
                for field in ("tilt_deg", "roll_deg"):
                    if field in action:
                        progressed |= abs(action[field] - after[field]) < abs(action[field] - before[field])
            else:
                target = action["gap_mm"]
                progressed = abs(target - after["gripper_gap_mm"]) < abs(target - before["gripper_gap_mm"])
            motion = {"before_xyz_m": before["ee_m"], "after_xyz_m": after["ee_m"],
                      "before_gap_mm": before["gripper_gap_mm"], "after_gap_mm": after["gripper_gap_mm"],
                      "toward_command": progressed and after["sim_t_s"] > before["sim_t_s"]}
        calls.append({"index": index, "skill": skill, "action": action,
                      "sensor_channels": list(observation.get("sensors", {})),
                      "wall_s": turn["wall_s"], "input_tokens": usage.get("input_tokens"),
                      "output_tokens": usage.get("output_tokens"), "usage_receipt_verified": receipt_ok,
                      "simulation_before_s": turn["simulation_before_s"], "simulation_after_s": turn["simulation_after_s"],
                      "execution_error": result.get("error") or turn.get("failure"), "motion": motion})
    return {"purpose": "development_only", "model": MODEL, "backend": backend, "held_out_episodes": 0,
            "decisions": len(calls), "calls": calls,
            "passed": bool(calls) and all(row["usage_receipt_verified"] for row in calls)
            and any(row["motion"] and row["motion"]["toward_command"] for row in calls)
            and not any(turn.get("failure") for turn in turns)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = calibration(args.case, json.loads((args.case.parent / "manifest.json").read_bytes())["backend"])
    if args.output:
        write_json(args.output, report)
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    raise SystemExit(0 if report["passed"] else 2)
