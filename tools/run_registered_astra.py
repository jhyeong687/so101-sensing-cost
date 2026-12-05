"""Validate or execute the registered 48-slot comparison through the direct Responses API."""
import argparse
import csv
import fcntl
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby, islice
from multiprocessing import get_context
from decimal import Decimal
from pathlib import Path

import mujoco
import numpy
import PIL

from direct_astra import Budget, DirectAstra, MAX_OUTPUT, project_key
from run_astra_study import (ROOT, MODEL, EFFORT, DropperKey, EpisodeKey, ThermalKey, PULSE_PROFILES,
                             SPACING, VISIBILITY, decision_contract, simulate, write_json)
from summarize_astra_study import RATE_SHORT, RATE_LONG

STUDY = ROOT / "experiments/2026-12-05"
RUN = ROOT / "runs/2026-12-05-direct"
TASK_SIZES = {"thermal_window": 6, "can_transfer": 6, "warm_transfer": 2, "dropper": 2}


def episode_key(row):
    task, fixture, seed = row["task"], row["fixture"], int(row["seed"])
    if task == "thermal_window" and fixture in PULSE_PROFILES:
        return ThermalKey(seed, fixture)
    if task == "dropper" and fixture in {"soft_right", "soft_left", "firm_right", "firm_left"}:
        spring, position = fixture.split("_")
        return DropperKey(seed, spring, position)
    if task in ("can_transfer", "warm_transfer"):
        visibility, spacing = fixture.split("/")
        if visibility in VISIBILITY and spacing in SPACING:
            return EpisodeKey(seed, visibility, spacing, "can" if task == "can_transfer" else "fixture")
    raise ValueError(f"Unknown registered scene: {row}")


def registration():
    with (STUDY / "assignments.csv").open() as file:
        rows = list(csv.DictReader(file))
    if [int(row["slot"]) for row in rows] != list(range(1, 49)):
        raise ValueError("Unexpected registered slots")
    scenes = defaultdict(list)
    for row in rows:
        episode_key(row)
        scenes[row["seed"]].append(row)
    distribution = Counter()
    for group in scenes.values():
        if sorted(row["arm"] for row in group) != list("ACE") or len({
                (r["task"], r["fixture"], r["wave"]) for r in group}) != 1:
            raise ValueError("Unmatched scene")
        distribution[group[0]["task"]] += 1
    if distribution != TASK_SIZES:
        raise ValueError("Unexpected task allocation")
    return rows


def manifest(rows):
    paths = [Path(__file__), *(ROOT / "tools" / n for n in ("direct_astra.py", "run_astra_study.py",
                                                          "accounting.py", "summarize_astra_study.py"))]
    paths += [p for p in (ROOT / "environment").rglob("*")
              if p.suffix in {".py", ".xml", ".json", ".stl", ".obj", ".png"} and p.is_file()]
    return {"backend": "direct_responses", "model": MODEL, "effort": EFFORT, "service_tier": "default",
            "max_output_tokens": MAX_OUTPUT, "image_detail": "high", "cache_ttl": "30m",
            "history_turns": 5, "history_media": "last_seen", "sparse_touch": True,
            "rate_card": {"date": "2026-12-05", "short": RATE_SHORT, "long": RATE_LONG},
            "main_study_cap_usd": 65, "package_versions": {"mujoco": mujoco.__version__,
                "numpy": numpy.__version__, "pillow": PIL.__version__},
            "call_limit": {task: 72 if task == "thermal_window" else 30 for task in TASK_SIZES},
            "runtime_hashes": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sorted(paths)}, "plan": rows}


def run_scene(items):
    rows, root, available_cap, config = items
    key = project_key(ROOT / ".env.local")
    if not key:
        raise ValueError("Experiment key unavailable to worker")
    # All workers use the same fixed cumulative limit and the same SQLite ledger.
    budget = Budget(root / "usage.sqlite3", available_cap, available_cap)
    try:
        for row in rows:
            if (root / "needs-review").exists():
                return 2
            task, arm = row["task"], row["arm"]
            name = row["seed"] + "-" + arm
            case = root / task / name
            agent = DirectAstra(root / task / "contracts" / arm, task, arm, key, budget, name)
            result = simulate(episode_key(row), arm, case, agent, config["call_limit"][task], 5,
                              "native_attachments", "event", "last_seen", task == "thermal_window", True)
            if result["outcome"] == "infrastructure_error":
                (root / "needs-review").touch()
                return 2
        return 0
    finally:
        budget.db.close()


def run(rows, root, credit, max_episodes, workers):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        config = manifest(rows)
        stored = root / "manifest.json"
        if stored.exists() and json.loads(stored.read_bytes()) != config:
            raise ValueError("Registered plan, runtime or settings changed since the first run")
        write_json(stored, config)
        budget = Budget(root / "usage.sqlite3", credit, config["main_study_cap_usd"])
        available_cap = Decimal(budget.cap) / 1_000_000_000
        budget.db.close()
        pending = []
        for row in rows:
            case = root / row["task"] / (row["seed"] + "-" + row["arm"])
            if not case.exists():
                pending.append(row)
                continue
            if not (case / "result.json").is_file():
                raise ValueError(f"Interrupted episode {case.name}; review its ledger before continuing")
            if json.loads((case / "result.json").read_bytes())["outcome"] == "infrastructure_error":
                raise ValueError(f"Review the infrastructure interruption in {case.name} before advancing")
        context = get_context("spawn")
        with ProcessPoolExecutor(max_workers=workers, mp_context=context) as pool:
            for _, wave in groupby(pending[:max_episodes], key=lambda r: r["wave"]):
                groups = (list(scene) for _, scene in groupby(wave, key=lambda r: r["seed"]))
                while batch := list(islice(groups, workers)):
                    dispatched = [(group, root, available_cap, config) for group in batch]
                    if any(list(pool.map(run_scene, dispatched))):
                        return 2
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Submit registered decisions using the experiment project key")
    mode.add_argument("--smoke", action="store_true", help="Test two decisions on a development can, capped at $5")
    p.add_argument("--remaining-credit-usd", type=Decimal, help="Verified credit available now for this study")
    p.add_argument("--episodes", type=int, default=12, help="Maximum new episodes in registered order")
    p.add_argument("--workers", type=int, choices=range(1, 5), default=2,
                   help="Concurrent scenes per wave; conditions of a single scene run in registered order")
    args = p.parse_args()
    rows = registration()
    if not (args.live or args.smoke):
        for row in rows:
            _, schema = decision_contract(row["task"], "event", row["task"] == "thermal_window", row["arm"])
            assert ("observe_after" in schema["required"]) == (row["arm"] == "E")
        print(f"{len(rows)} slots, {len({r['seed'] for r in rows})} matched scenes, 4 tasks, 0 API calls")
        return 0
    if args.episodes < 1 or args.remaining_credit_usd is None or not args.remaining_credit_usd.is_finite() or args.remaining_credit_usd <= 0:
        p.error("Provide a positive verified remaining credit amount and episode count")
    key = project_key(ROOT / ".env.local")
    if not key:
        p.error("The experiment project key is unavailable")
    if args.smoke:
        root = RUN.parent / "2026-12-05-direct-calibration"
        root.mkdir(parents=True, exist_ok=True)
        case = root / "development-can-A"
        with (root / "run.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if case.exists():
                p.error("The calibration attempt already exists; inspect its ledger before retrying")
            budget = Budget(root / "usage.sqlite3", args.remaining_credit_usd, 5)
            try:
                agent = DirectAstra(root / "contract", "can_transfer", "A", key, budget, case.name)
                simulate(EpisodeKey(2026155000, "labelled", "open", "can"), "A", case, agent, 2, 5,
                         "native_attachments", "event", "last_seen", False, True)
                turns = [json.loads(line) for line in (case / "turns.jsonl").read_text().splitlines()]
                passed = bool(turns) and all(t.get("action") and t.get("request_id") and t.get("rate_card_usd")
                                             and "error" not in t["result"] and "failure" not in t for t in turns)
                write_json(root / "check.json", {"purpose": "development_only", "passed": passed,
                           "decisions": len(turns), "model": MODEL, "condition": "A",
                           "held_out_episodes": 0})
                return 0 if passed else 2
            finally:
                budget.db.close()
    status = run(rows, RUN, args.remaining_credit_usd, args.episodes, args.workers)
    # Render after the workers finish so encoding cannot change their observed inference latency.
    from episode_films import export_registered
    export_registered(RUN, RUN / "films")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
