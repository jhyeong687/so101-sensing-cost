"""Exercise direct transport locally on non-evaluation scenes. No requests leave the process."""
import argparse
import base64
import csv
import hashlib
import json
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from io import BytesIO
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from direct_astra import Budget, DirectAstra, MAX_OUTPUT
from run_astra_study import simulate, write_json
from run_registered_astra import STUDY, episode_key, manifest


def scene_check(job):
    root, row = job
    task, arm = row["task"], row["arm"]
    name = row["seed"] + "-" + arm
    path = root / task / name
    captures = []
    counted = {}
    budget = Budget(root / "mock.sqlite3", Decimal(10), 10)

    def local_reply(endpoint, payload, key, trace):
        assert key is None
        if endpoint == "/input_tokens":
            counted[trace.removesuffix("-count")] = payload.copy()
            return {"input_tokens": 7000}, "mock-count"
        assert all(counted[trace][k] == payload[k] for k in counted[trace])
        assert payload["service_tier"] == "default" and payload["max_output_tokens"] == MAX_OUTPUT
        assert payload["reasoning"]["effort"] == "xhigh" and payload["store"] is False
        content = payload["input"][0]["content"]
        prompt = json.loads(content[0]["text"])
        digests = []
        for part in content[1:]:
            data = base64.b64decode(part["image_url"].removeprefix("data:image/png;base64,"), validate=True)
            with Image.open(BytesIO(data)) as img:
                img.verify()
            digests.append(hashlib.sha256(data).hexdigest())
        latest = prompt["latest_observation"].get("sensors", {})
        captures.append({"images": digests, "channels": list(latest)})
        schema = payload["text"]["format"]["schema"]
        action = dict.fromkeys(schema["required"])
        action.update(skill="set_grip", gap_mm=50)
        if arm == "E":
            action["observe_after"] = ["feel_contact", "sense_heat", "listen"]
        if len(captures) == 2:
            action = dict.fromkeys(schema["required"])
            action["skill"] = "give_up"
        return {"id": "mock-" + trace, "model": payload["model"], "status": "completed",
                "service_tier": "default", "output": [{"type": "message", "content": [
                    {"type": "output_text", "text": json.dumps(action)}]}],
                "usage": {"input_tokens": 7000, "input_tokens_details": {"cached_tokens": 250, "cache_write_tokens": 100},
                          "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 20}}}, "mock-request"

    try:
        with patch("direct_astra.post", side_effect=local_reply):
            agent = DirectAstra(root / task / "contracts" / arm, task, arm, None, budget, name)
            result = simulate(episode_key(row), arm, path, agent, 2, 5, "native_attachments",
                              "event", "last_seen", task == "thermal_window", True)
        assert result["reason"] == "gave_up" and len(captures) == 2
        ledger = [json.loads(s) for s in (path / "turns.jsonl").read_text().splitlines()]
        for actual, turn in zip(captures, ledger, strict=True):
            assert actual["images"] == turn["image_sha256"]
            assert Decimal(turn["rate_card_usd"]) == Decimal(".0563")
        assert len(captures[0]["channels"]) == (8 if arm == "A" else 0)
        if arm == "E":
            assert set(captures[1]["channels"]) == {"thermal", "touch_left", "touch_right", "audio"}
        if arm == "C":
            assert not captures[1]["channels"]
        return dict(task=task, arm=arm, steps=2, images=sum(len(c["images"]) for c in captures))
    finally:
        budget.db.close()


def budget_checks(root):
    db = root / "interrupted.sqlite3"
    first = Budget(db, Decimal(".5"), 5)
    first.reserve("trace-1", "development", 1, 1000)
    first.db.close()
    second = Budget(db, Decimal(".5"), 5)
    try:
        second.reserve("trace-2", "next", 1, 1000)
    except ValueError as e:
        assert str(e) == "study_budget_limit"
    else:
        raise AssertionError("An uncertain generation was budgeted twice")
    second.db.close()


def check_films(root, rows):
    from episode_films import export_registered
    write_json(root / "manifest.json", manifest(rows))
    folder = root / "films"
    export_registered(root, folder)
    export_registered(root, folder)
    entries = json.loads((folder / "index.json").read_text())["films"]
    assert len(entries) == len(rows)
    for entry in entries:
        case = folder / entry["path"]
        record = json.loads((case / "record.json").read_text())
        assert record["endpoint"]["recorded_reason"] == "gave_up" and len(record["events"]) == 2
        assert record["real_clock"]["duration_s"] > 0 and (case / "audio.wav").stat().st_size > 44
        assert "elapsed.mp4" not in record["media_sha256"]
        for filename, checksum in record["media_sha256"].items():
            assert hashlib.sha256((case / filename).read_bytes()).hexdigest() == checksum
        if entry["case"].endswith("-E"):
            assert set(record["events"][1]["new_sample_times_s"]) == {"touch_left", "touch_right", "thermal", "audio"}
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(case / "episode.mp4"), "-f", "null", "-"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--films", action="store_true", help="Export, replay, and decode all 12 development films")
    args = parser.parse_args()
    with (STUDY / "assignments.csv").open() as file:
        wave = [r for r in csv.DictReader(file) if r["wave"] == "1"]
    assert len(wave) == 12
    # Development seeds are disjoint from the prospective 16-scene allocation.
    tasks = sorted({row["task"] for row in wave})
    for row in wave:
        row["seed"] = str(2026155100 + tasks.index(row["task"]))
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        budget_checks(root)
        with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
            checks = list(pool.map(scene_check, [(root, row) for row in wave]))
        ledger = Budget(root / "mock.sqlite3", 10, 10)
        assert ledger.db.execute("SELECT COUNT(*), SUM(estimated_nano) FROM calls").fetchone() == (24, 24*56300000)
        ledger.db.close()
        if args.films:
            check_films(root, wave)
    assert Counter(r["arm"] for r in checks) == {"A": 4, "C": 4, "E": 4}
    output = {"source": "local protocol test with scripted replies", "external_model_calls": 0,
              "held_out_episodes": 0, "workers": 2, "checks": checks,
              "interrupted_budget_held_on_restart": True}
    write_json(STUDY / "direct-protocol-check.json", output)
    print("Verified 12 development episodes, 24 scripted transitions, 0 remote calls")


if __name__ == "__main__":
    main()
