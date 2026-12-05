"""Read-only JSON report of the registered A/C/E direct Responses study.

Usage: .venv/bin/python tools/summarize_registered_astra.py [--run-root PATH]
Success rates conditional on robot-scored outcomes exclude infrastructure errors.
All 48 assignments remain visible, including interrupted and unstarted episodes.
Costs are rate-card estimates from direct Responses receipts. Invoice data is absent.
"""
import argparse
from dataclasses import asdict
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from accounting import estimate_call
from run_registered_astra import RUN, episode_key, registration
from summarize_astra_study import LONG_CONTEXT

SCORED = {"success", "failed", "timeout"}
STATUSES = ("not_started", "in_progress_or_interrupted", "infrastructure_error", "success", "failed", "timeout")
TOKEN_FIELDS = ("input", "output", "cached_input", "cache_write_input", "reasoning_output")
NANO = Decimal(10**9)


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def usd(nano):
    return str(Decimal(nano) / NANO) if nano is not None else None


def sum_known(values):
    known = [x for x in values if x is not None]
    return sum(known) if known else None


def read_ledger(root):
    by_episode = defaultdict(dict)
    path = root / "usage.sqlite3"
    if path.is_file():
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT * FROM calls ORDER BY episode, step"):
                by_episode[row["episode"]][row["step"]] = dict(row)
        finally:
            db.close()
    return by_episode


def token_counts(raw):
    detail = raw.get("input_tokens_details") or {}
    counts = dict(input=raw.get("input_tokens"), output=raw.get("output_tokens"),
                  cached_input=detail.get("cached_tokens"), cache_write_input=detail.get("cache_write_tokens"),
                  reasoning_output=(raw.get("output_tokens_details") or {}).get("reasoning_tokens"))
    if any(x is not None and (type(x) is not int or x < 0) for x in counts.values()):
        raise ValueError("Invalid provider token receipt")
    return counts


def case_summary(root, row, ledger, card):
    path = root / row["task"] / (row["seed"] + "-" + row["arm"])
    attempts, turns = (read_lines(path / (s + ".jsonl")) for s in ("attempts", "turns"))
    for entries in (attempts, turns):
        if [x["index"] for x in entries] != list(range(1, len(entries) + 1)):
            raise ValueError(f"Non-consecutive call indices in {path}")
    if len(turns) > len(attempts) or any(i < 1 or i > len(attempts) for i in ledger):
        raise ValueError(f"Unmatched provider call or turn in {path}")
    result_file = path / "result.json"
    result = json.loads(result_file.read_bytes()) if result_file.exists() else {}
    state = "not_started"
    if path.exists() or ledger:
        state = "in_progress_or_interrupted"
    if result:
        state = result["outcome"]
        if (state not in SCORED | {"infrastructure_error"} or
            result["condition"] != row["arm"] or result["key"] != asdict(episode_key(row)) or
            result["calls"] != len(turns) or len(turns) != len(attempts)):
            raise ValueError(f"Inconsistent terminal episode in {path}")
    for turn in turns:
        idx = turn["index"]
        if turn["backend"] != "direct_responses" or turn["submitted_utc"] != attempts[idx - 1]["submitted_utc"]:
            raise ValueError(f"Mixed backend or attempt in {path} turn {idx}")
        dbrow = ledger.get(idx)
        if turn.get("generation_submitted_utc") and not dbrow:
            raise ValueError(f"Missing generation reservation in {path} turn {idx}")
        if dbrow and (dbrow["trace"] != turn["client_request_id"] or
                      dbrow["response_id"] != turn.get("response_id") or dbrow["request_id"] != turn.get("request_id")):
            raise ValueError(f"Mismatched provider identity in {path} turn {idx}")

    totals = []
    estimates = []
    reserves = []
    for dbrow in ledger.values():
        raw = json.loads(dbrow["usage_json"] or "null")
        if raw:
            counts = token_counts(raw)
            totals.append(counts)
        estimate = dbrow["estimated_nano"]
        if estimate is None:
            reserves.append(dbrow["reserved_nano"])
        else:
            if not raw or counts["input"] is None:
                raise ValueError(f"Estimate without usage in {path}")
            rates = card["long" if counts["input"] > LONG_CONTEXT else "short"]
            price = estimate_call(counts, rates)
            if price is None or int(price * NANO) != estimate:
                raise ValueError(f"Receipt does not reproduce the estimate in {path}")
            estimates.append(estimate)
    first = attempts[0]["submitted_utc"] if attempts else None
    last = turns[-1]["finished_utc"] if turns else None
    span = (datetime.fromisoformat(last) - datetime.fromisoformat(first)).total_seconds() if first and last else None
    return {**row, "status": state, "reason": result.get("reason"), "attempts": len(attempts),
            "logged_turns": len(turns), "reserved_generations": len(ledger), "usage_receipts": len(totals),
            "priced_receipts": len(estimates), "unresolved_reservations": len(reserves),
            "unresolved_reserved_usd": usd(sum(reserves)) if reserves else None,
            "known_estimate_usd": usd(sum_known(estimates)),
            "episode_estimate_usd": usd(sum(estimates)) if estimates and not reserves and result else None,
            "usage_known_subtotal": {k: sum_known(t[k] for t in totals) for k in TOKEN_FIELDS},
            "first_attempt_utc": first, "last_logged_response_utc": last, "observed_response_span_s": span,
            "simulation_s": result.get("simulation_s"),
            **{k: sum_known(t.get(k) for t in turns)
               for k in ("generation_wall_s", "input_count_s", "encoding_s", "wall_s", "local_s")}}


def subtotal_usd(rows, field):
    value = sum_known(Decimal(r[field]) if r[field] is not None else None for r in rows)
    return str(value) if value is not None else None


def grouped(rows):
    statuses = Counter(r["status"] for r in rows)
    n = sum(statuses[s] for s in SCORED)
    terminal = n + statuses["infrastructure_error"]
    return {"assigned": len(rows), "robot_scored": n, "terminal": terminal,
            "by_status": {s: statuses[s] for s in STATUSES},
            "success_rate_scored": statuses["success"] / n if n else None,
            "final_success_fraction_all_assigned": statuses["success"] / len(rows) if terminal == len(rows) else None,
            **{k: sum(r[k] for r in rows) for k in
               ("attempts", "logged_turns", "reserved_generations", "usage_receipts", "priced_receipts", "unresolved_reservations")},
            "usage_known_subtotal": {k: sum_known(r["usage_known_subtotal"][k] for r in rows) for k in TOKEN_FIELDS},
            "known_estimate_usd": subtotal_usd(rows, "known_estimate_usd"),
            "unresolved_reserved_usd": subtotal_usd(rows, "unresolved_reserved_usd"),
            **{k: sum_known(r[k] for r in rows) for k in ("simulation_s", "generation_wall_s", "input_count_s", "encoding_s", "wall_s", "local_s")}}


def paired(rows, base):
    scenes = defaultdict(dict)
    for row in rows:
        scenes[(row["task"], row["seed"], row["fixture"])][row["arm"]] = row
    pairs = []
    for (task, seed, fixture), scene in scenes.items():
        e, b = scene["E"], scene[base]
        if e["status"] not in SCORED or b["status"] not in SCORED:
            continue
        cost = None
        if all(r["episode_estimate_usd"] is not None for r in (e, b)):
            cost = str(Decimal(e["episode_estimate_usd"]) - Decimal(b["episode_estimate_usd"]))
        pairs.append({"task": task, "seed": seed, "fixture": fixture, "status_E": e["status"],
                      "status_" + base: b["status"], "success_difference": int(e["status"] == "success") - int(b["status"] == "success"),
                      "turn_difference": e["logged_turns"] - b["logged_turns"], "rate_card_usd_difference": cost})
    return {"assigned_pairs": len(scenes), "robot_scored_pairs": len(pairs),
            "fully_priced_pairs": sum(p["rate_card_usd_difference"] is not None for p in pairs), "pairs": pairs}


def report(root):
    plan = registration()
    ledger = read_ledger(root)
    manifest_file = root / "manifest.json"
    config = json.loads(manifest_file.read_bytes()) if manifest_file.exists() else {}
    if config and (config["backend"] != "direct_responses" or config["plan"] != plan):
        raise ValueError("Direct manifest differs from the registered allocation")
    names = {r["seed"] + "-" + r["arm"] for r in plan}
    registered_paths = {root / r["task"] / (r["seed"] + "-" + r["arm"]) for r in plan}
    archived_paths = {p.parent for filename in ("attempts.jsonl", "turns.jsonl", "result.json")
                      for p in root.glob("*/*/" + filename)}
    if archived_paths - registered_paths:
        raise ValueError("Unregistered episode archive in study root")
    if set(ledger) - names:
        raise ValueError("Unregistered generation in study ledger")
    if not config and (ledger or archived_paths):
        raise ValueError("Run evidence exists without a direct study manifest")
    episodes = [case_summary(root, r, ledger[r["seed"] + "-" + r["arm"]], config.get("rate_card", {})) for r in plan]
    if not config and any(r["status"] != "not_started" for r in episodes):
        raise ValueError("Episode directory exists without a direct study manifest")
    return {"source": str(root), "manifest_present": bool(config), "rate_card": config.get("rate_card"),
            "provider_billed_usd": None, "all": grouped(episodes),
            "by_arm": {arm: grouped([r for r in episodes if r["arm"] == arm]) for arm in "ACE"},
            "by_task_and_arm": {task: {arm: grouped([r for r in episodes if r["task"] == task and r["arm"] == arm])
                                       for arm in "ACE"} for task in sorted({r["task"] for r in plan})},
            "E_minus_C": paired(episodes, "C"), "E_minus_A": paired(episodes, "A"), "episodes": episodes,
            "interpretation": ["Only robot-scored episodes enter paired outcomes. Timeout is a protocol stop.",
                "Assigned denominators include infrastructure errors. An unfinished allocation has no final success fraction.",
                "Known token subcounts include only reported fields. Cached and reasoning counts are subsets.",
                "Costs price provider receipts at the locked rate card. An unresolved reservation is an upper bound.",
                "Wall durations sum individual calls, including concurrent calls. Response spans omit final physics and setup."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, default=RUN)
    print(json.dumps(report(parser.parse_args().run_root), indent=2, ensure_ascii=False, allow_nan=False))
