"""Compare the registered scene-weighted and equal-task-weighted outcomes."""
import json
from collections import Counter
from statistics import mean

from analyze import HERE, TASKS, analyze, write_csv


def summarize(rows):
    by_task = {(task, arm): [r for r in rows if r["task"] == task and r["condition"] == arm]
               for task in TASKS for arm in "ACE"}
    table = []
    for (task, arm), group in by_task.items():
        if not group or any(r["estimated_usd"] is None for r in group):
            raise ValueError("Incomplete receipt coverage in resumed trajectories")
        n = len(group)
        successes = sum(r["outcome"] == "success" for r in group)
        cost = sum(r["estimated_usd"] for r in group)
        table.append(dict(task=task, arm=arm, scenes=n, completed=successes, success_fraction=successes/n,
                          mean_calls=mean(r["calls"] for r in group),
                          mean_standalone=mean(r["sensor_requests"] for r in group),
                          mean_receipted_usd=cost/n, usd_per_success=cost/successes if successes else None))
    balanced = {}
    for arm in "ACE":
        group = [x for x in table if x["arm"] == arm]
        row = {k: mean(x[k] for x in group)
               for k in ("success_fraction", "mean_calls", "mean_standalone", "mean_receipted_usd")}
        row["usd_per_success"] = (row["mean_receipted_usd"]/row["success_fraction"]
                                  if row["success_fraction"] else None)
        balanced[arm] = row

    discordances = {}
    for reference in ("C", "A"):
        joint = Counter()
        for task in TASKS:
            successes = {a: {r["seed"]: r["outcome"] == "success" for r in by_task[task, a]}
                         for a in (reference, "E")}
            if successes[reference].keys() != successes["E"].keys():
                raise ValueError("Scene mismatch")
            for seed, baseline in successes[reference].items():
                joint[baseline, successes["E"][seed]] += 1
        discordances["E-"+reference] = {name: joint[pair] for name, pair in
            (("both", (True, True)), ("endpoint_only", (False, True)),
             ("reference_only", (True, False)), ("neither", (False, False)))}
    return table, dict(equal_task_weight=balanced, paired_success=discordances)


if __name__ == "__main__":
    rows, _, _, summary = analyze()
    if summary["terminal"] != 48 or any(r["outcome"] == "infrastructure_error" for r in rows):
        raise SystemExit("The registered cohort still needs review")
    table, results = summarize(rows)
    write_csv(HERE/"by-task.csv", table)
    (HERE/"task-balance.json").write_text(json.dumps(results, indent=2, allow_nan=False)+"\n")
