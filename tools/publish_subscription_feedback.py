"""Build a dated public snapshot from the new subscription cohort, including unsuccessful cases."""
import json
import shutil
from datetime import datetime, timezone

from episode_films import export_registered
from run_astra_study import ROOT, write_json
from run_subscription_feedback import RUN
from summarize_astra_study import episode

PUBLIC = ROOT / "docs/sensing-feedback/executions"


def main():
    manifest = json.loads((RUN / "manifest.json").read_bytes())
    if manifest["backend"] != "chatgpt_subscription_codex_cli":
        raise ValueError("Expected the subscription cohort")
    export_registered(RUN, RUN / "films")
    catalog = json.loads((RUN / "films/index.json").read_bytes())
    films = {r["slot"]: r for r in catalog["films"]}
    rows = []
    for item in manifest["plan"]:
        case = item["seed"] + "-" + item["arm"]
        src = RUN / item["task"] / case
        row = dict(slot=int(item["slot"]), task=item["task"], arm=item["arm"], seed=int(item["seed"]),
                   status="started" if (src / "attempts.jsonl").exists() else "not_started")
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
        rows.append(row)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    write_json(PUBLIC / "index.json", dict(as_of_utc=datetime.now(timezone.utc).isoformat(),
               backend=manifest["backend"], parallel_workers=manifest["workers"], cases=rows))
    print(f"{len(films)}/{len(rows)} terminal episodes with checked films")


if __name__ == "__main__":
    main()
