"""Count rejected action/observation bundles and the observed next action."""
import argparse
import json
from collections import Counter
from pathlib import Path

from analyze import CURRENT, HERE, lines, registration, write_csv
from run_astra_study import OBSERVATIONS


def inspect(root=CURRENT):
    scenes, losses = [], []
    for item in registration():
        if item["arm"] != "E":
            continue
        folder = root/item["task"]/(item["seed"]+"-E")
        if not (folder/"result.json").exists():
            continue
        calls = lines(folder/"turns.jsonl")
        split = "discovery" if item["wave"] == "1" else "replication"
        row = dict(split=split, task=item["task"], seed=item["seed"], fixture=item["fixture"],
                   bundled_commands=0, rejected_without_update=0)
        for i, call in enumerate(calls):
            command = call.get("action") or {}
            skills = command.get("observe_after")
            if command.get("skill") not in {"move","set_grip"} or not skills:
                continue
            row["bundled_commands"] += 1
            result = call["result"]
            time = call["simulation_before_s"]
            if not result.get("error") or result.get("sensors") or time != call["simulation_after_s"]:
                continue
            row["rejected_without_update"] += 1
            wanted = {channel for s in skills for channel in OBSERVATIONS[s]}
            following = calls[i+1] if i+1 < len(calls) else None
            nxt = following or {}
            returned = nxt.get("result",{}).get("sensors",{})
            matches = {ch:sample["t_s"] for ch,sample in returned.items() if ch in wanted}
            usage = nxt.get("usage") or {}
            losses.append(dict(split=split,task=item["task"],seed=item["seed"],call=call["index"],
                               physical_time_s=time,requested_channels=" ".join(sorted(wanted)),
                               rejection=result["error"],next_skill=(nxt.get("action") or {}).get("skill"),
                               next_returned_matching_times=json.dumps(matches,sort_keys=True),
                               next_newer_matching_channels=" ".join(sorted(ch for ch,t in matches.items() if t>time)),
                               next_wall_s=nxt.get("wall_s"),next_input_tokens=usage.get("input_tokens"),
                               next_output_tokens=usage.get("output_tokens")))
        scenes.append(row)
    return scenes,losses


def counts(scenes,losses):
    summary = {}
    for split in ("discovery","replication"):
        group = [r for r in scenes if r["split"] == split]
        missing = [r for r in losses if r["split"] == split]
        summary[split] = dict(scenes=len(group),bundled=sum(r["bundled_commands"] for r in group),
                              lost=sum(r["rejected_without_update"] for r in group),
                              affected_scenes=sum(r["rejected_without_update"]>0 for r in group),
                              next_newer_matches=sum(bool(r["next_newer_matching_channels"]) for r in missing),
                              next_skills=dict(Counter(r["next_skill"] for r in missing)))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save",action="store_true")
    settings = parser.parse_args()
    scenes,losses = inspect()
    results = counts(scenes,losses)
    print(json.dumps(results,indent=2))
    if settings.save:
        if len(scenes) != 16:
            raise SystemExit("Replication is still running")
        write_csv(HERE/"bundle-opportunities.csv",scenes)
        if losses:
            write_csv(HERE/"missing-bundles.csv",losses)
        (HERE/"rejections.json").write_text(json.dumps(results,indent=2)+"\n")
