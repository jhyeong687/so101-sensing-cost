"""Freeze a separate future B/E contrast for the latch fixture, without scheduling any paid jobs."""
import csv
import itertools
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    treatments = list(itertools.product(("visible", "occluded"), ("normal", "first_miss"),
                                        ("coherent", "distractor")))
    rng = random.Random(2026120502)
    first_orders = ["BE"] * 4 + ["EB"] * 4
    rng.shuffle(first_orders)
    scenes = []
    for cell, (visibility, engagement, sound) in enumerate(treatments):
        for replicate in range(2):
            seed = 2026171000 + 2 * cell + replicate
            order = first_orders[cell]
            if replicate == 1:
                order = order[::-1]
            scenes.append((replicate, seed, visibility, engagement, sound, order))
    # Both halves cover the eight crossed cells before a second replicate is added.
    schedule = []
    for batch in range(2):
        block = [scene for scene in scenes if scene[0] == batch]
        rng.shuffle(block)
        for _, seed, visibility, engagement, sound, order in block:
            for arm in order:
                schedule.append([len(schedule) + 1, batch + 1, seed, visibility, engagement, sound, arm])
    with (HERE.parent / "assignments.csv").open(newline="") as source:
        current = {int(row["seed"]) for row in csv.DictReader(source)}
    assert len(schedule) == 32 and len({s[2] for s in schedule}) == 16
    assert not current.intersection(s[2] for s in schedule)
    with (HERE / "supplemental-latch-design.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("slot", "block", "scene_seed", "visibility", "engagement", "sound", "arm"))
        writer.writerows(schedule)


if __name__ == "__main__":
    main()
