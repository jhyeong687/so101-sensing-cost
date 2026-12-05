"""Build a dated public snapshot from the new subscription cohort, including unsuccessful cases."""
import csv
import json
import shutil
from datetime import datetime, timezone

from episode_films import export_registered
from publish_call_inputs import export as export_inputs
from run_astra_study import ROOT, write_json
from run_subscription_feedback import RUN
from summarize_astra_study import episode

PUBLIC = ROOT / "docs/sensing-feedback/executions"


def publish_calls(destination, record, inputs):
    fields = ("call", "skill", "command_json", "before_sim_s", "after_sim_s", "model_wall_s",
              "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens",
              "new_sensor_times_s", "repeated_sensor_times_s", "history_sensor_times_s",
              "returned_sensor_times_s", "error", "prompt_sha256")
    with (destination / "calls.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fields, lineterminator="\n")
        writer.writeheader()
        for event, packet in zip(record["events"], inputs["calls"], strict=True):
            usage = event["usage"] or {}
            writer.writerow(dict(call=event["call"],skill=event["skill"],command_json=json.dumps(event["action"]),
                before_sim_s=event["at_s"],after_sim_s=event["until_s"],model_wall_s=event["wall_s"],
                **{k:usage.get(k) for k in fields[6:10]},new_sensor_times_s=json.dumps(event["new_sample_times_s"]),
                repeated_sensor_times_s=json.dumps(event["repeated_sample_times_s"]),
                history_sensor_times_s=json.dumps(event["history_raw_times_s"]),
                returned_sensor_times_s=json.dumps(packet["result"]["sensor_times"]),
                error=event["error"],prompt_sha256=event["prompt_sha256"]))


def main():
    manifest = json.loads((RUN / "manifest.json").read_bytes())
    if manifest["backend"] != "chatgpt_subscription_codex_cli":
        raise ValueError("Expected the subscription cohort")
    export_registered(RUN, RUN / "films")
    catalog = json.loads((RUN / "films/index.json").read_bytes())
    films = {r["slot"]: r for r in catalog["films"]}
    rows = []
    incidents = [entry for path in sorted((RUN/"transport-incidents").glob("*/incidents.json"))
                 for entry in json.loads(path.read_bytes())]
    for item in manifest["plan"]:
        case = item["seed"] + "-" + item["arm"]
        src = RUN / item["task"] / case
        row = dict(slot=int(item["slot"]), task=item["task"], arm=item["arm"], seed=int(item["seed"]),
                   status="started" if (src / "attempts.jsonl").exists() else "not_started")
        interrupted = [entry for entry in incidents if entry["task"]==item["task"] and entry["case"]==case]
        if interrupted:
            row["routing_outages"] = [{"submitted_utc":r["submitted_utc"], "finished_utc":r["finished_utc"],
                "call":r.get("failed_call",1),"wall_s":r["wall_s"],"prompt_sha256":r["prompt_sha256"]} for r in interrupted]
        film = films.get(row["slot"])
        if film:
            summary = episode(src, {"condition": item["arm"], "seed": int(item["seed"])})
            if summary["outcome"] != film["outcome"]:
                raise ValueError(f"Replay and original terminal outcome differ at {case}")
            mission = json.loads((src / "prompt-001.json").read_bytes())["mission"]
            row.update(status=summary["outcome"], reason=summary["reason"], goal=mission["goal"], calls=summary["calls"],
                       receipts=summary["usage_receipts"], input_tokens=summary["input_tokens"],
                       output_tokens=summary["output_tokens"], estimated_usd=summary["estimated_usd"],
                       elapsed_s=film["elapsed_s"], simulation_s=summary["simulation_s"], path=film["path"])
            destination = PUBLIC / film["path"]
            destination.mkdir(parents=True, exist_ok=True)
            for name in ("record.json", "episode.mp4", "poster.webp"):
                source = RUN / "films" / film["path"] / name
                if not (destination / name).is_file() or name == "record.json":
                    shutil.copyfile(source, destination / name)
            # Keep exactly the images and taxels that crossed the decision boundary.
            packet_file = destination / "inputs.json"
            record = json.loads((destination / "record.json").read_bytes())
            inputs = export_inputs(lambda name: (src.parent / name).read_bytes(), case)
            inputs["source_turns_sha256"] = record["source_sha256"]["turns.jsonl"]
            fields = json.loads((RUN / "films" / film["path"] / "forces.json").read_bytes())
            inputs["positions_mm"] = fields["positions_mm"]
            tmp = packet_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(inputs,ensure_ascii=False,separators=(",",":"))+"\n")
            tmp.replace(packet_file)
            publish_calls(destination, record, inputs)
        rows.append(row)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    write_json(PUBLIC / "index.json", dict(as_of_utc=datetime.now(timezone.utc).isoformat(),
               backend=manifest["backend"], parallel_workers=manifest["workers"], cases=rows))
    print(f"{len(films)}/{len(rows)} terminal episodes with checked films")


if __name__ == "__main__":
    main()
