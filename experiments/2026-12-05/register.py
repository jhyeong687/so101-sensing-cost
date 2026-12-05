"""Generate the prospective assignment and reanalyze the four historical pairs without API access."""
import csv
import itertools
import random
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "2026-12-02/data/agents"
SENSING = ("look_left", "look_right", "look_wrist", "feel_contact", "sense_heat", "measure_depth", "listen")


def save(name, rows):
    with (HERE / name).open("w", newline="") as file:
        writer = csv.DictWriter(file, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def historical():
    calls = []
    for table in sorted(BASE.glob("*/transport-calls.csv")):
        with table.open() as file:
            calls.extend(csv.DictReader(file))
    assert len({(r["case"], r["call"]) for r in calls}) == len(calls) == 112
    rows = []
    for arm in ("A", "C"):
        items = [r for r in calls if r["arm"] == arm]
        for field, values in (("task", sorted({r["task"] for r in items})), ("action", SENSING)):
            for value in values:
                group = [r for r in items if r[field] == value]
                waits = [float(r["response_wall_s"]) for r in group]
                rows.append(dict(arm=arm, group_axis=field, group=value, calls=len(group),
                                 wait_sum_s=round(sum(waits), 3),
                                 wait_median_s=round(median(waits), 3) if waits else "",
                                 wait_max_s=round(max(waits), 3) if waits else "",
                                 rate_card_subtotal_usd=sum(Decimal(r["usd"]) for r in group)))
    save("prior-call-latency.csv", rows)


def register():
    # Each wave traverses all four tasks before any task receives another replicate.
    rng = random.Random(20261205)
    orders = list(itertools.permutations("ACE"))
    fixtures = {
        "can_transfer": ["thermal_only/open", "labelled/close", "thermal_only/close",
                         "labelled/open", "thermal_only/open", "labelled/close"],
        "thermal_window": ["late_hot", "early_near", "early_hot", "late_near", "early_hot", "late_near"],
        "warm_transfer": ["thermal_only/open", "labelled/close"],
        "dropper": ["firm_left", "soft_right"],
    }
    assignments = defaultdict(list)
    for task, strata in fixtures.items():
        rng.shuffle(orders)
        assignments[task] = list(zip(strata, orders))
    rows = []
    for wave in range(6):
        tasks = [name for name in fixtures if len(assignments[name]) > wave]
        rng.shuffle(tasks)
        for task in tasks:
            fixture, order = assignments[task][wave]
            seed = 2026156000 + list(fixtures).index(task) * 100 + wave
            for arm in order:
                rows.append(dict(slot=len(rows)+1, wave=wave+1, task=task, seed=seed,
                                 fixture=fixture, arm=arm))
    assert len(rows) == 48 and len({r["seed"] for r in rows}) == 16
    save("assignments.csv", rows)


if __name__ == "__main__":
    historical()
    register()
