"""Matched estimands for the assigned finite pilot. Unobserved slot grades are binary."""
from collections import defaultdict
from math import comb
from statistics import mean

from summarize_astra_study import matched


def contrast(plan, episodes):
    final = {(r["seed"], r["condition"]): r for r in episodes}
    by_seed = defaultdict(dict)
    for assignment in plan:
        seed, arm = assignment["seed"], assignment["condition"]
        by_seed[seed][arm] = final.get((seed, arm))
    assert all(set(pair) == {"A", "C"} for pair in by_seed.values())
    n = len(by_seed)
    counts = {arm: {"success": 0, "pending": 0, "infrastructure": 0} for arm in ("A", "C")}
    discordant = defaultdict(int)
    matched_profiles = []
    for seed, pair in by_seed.items():
        for arm, value in pair.items():
            counts[arm]["pending"] += value is None
            if value is not None:
                counts[arm]["success"] += value["outcome"] == "success"
                counts[arm]["infrastructure"] += value["outcome"] == "infrastructure_error"
        if all(value is not None for value in pair.values()):
            a, c = pair["A"], pair["C"]
            discordant[(a["outcome"] == "success", c["outcome"] == "success")] += 1
            matched_profiles.extend((a, c))
    a, c = counts["A"], counts["C"]
    difference = c["success"] - a["success"]
    bounds = [(difference-a["pending"])/n, (difference+c["pending"])/n]
    # The underlying robot outcome after an interrupted service call is unobserved.
    uninterrupted_bounds = [(difference-a["pending"]-a["infrastructure"])/n,
                            (difference+c["pending"]+c["infrastructure"])/n]
    pairs = matched(matched_profiles)
    for pair in pairs:
        group = by_seed[pair["seed"]]
        for arm, item in group.items():
            for key in ("calls", "outcome", "reason", "estimated_usd", "usage_receipts",
                        "known_estimated_subtotal_usd", "estimated_usd_at_uncached_read_rate"):
                pair[f"{key}_{arm}"] = item[key]
        for key in ("spring", "position", "sample"):
            if key in group["A"]: pair[key] = group["A"][key]
    fully_priced = [p for p in pairs if p["estimate_ratio_C_over_A"] is not None]
    ratio = None
    if fully_priced:
        ratio = sum(p["estimated_usd_C"] for p in fully_priced)/sum(p["estimated_usd_A"] for p in fully_priced)
    confirmed = {}
    missing = {}
    for arm in ("A", "C"):
        confirmed[arm] = sum(p[f"known_estimated_subtotal_usd_{arm}"] or 0 for p in pairs)
        missing[arm] = sum(p[f"calls_{arm}"]-p[f"usage_receipts_{arm}"] for p in pairs)
    gain, loss = discordant[False, True], discordant[True, False]
    d = gain + loss
    p_value = min(1., 2*sum(comb(d,k) for k in range(min(gain,loss)+1))/(2**d)) if d else None
    return {
        "assigned_pairs": n, "terminal_pairs": len(pairs), "arm_status": counts,
        "operational_delta_bounds_over_assigned": bounds,
        "robot_success_delta_bounds_if_interrupted_episodes_are_unknown": uninterrupted_bounds,
        "terminal_pairs_with_no_infrastructure_termination":
            sum(p["outcome_A"]!="infrastructure_error" and p["outcome_C"]!="infrastructure_error" for p in pairs),
        "both_successful": discordant[True, True], "only_selective_successful": gain,
        "only_full_successful": loss, "neither_successful": discordant[False, False],
        "paired_success_difference_on_terminal_pairs": (gain-loss)/len(pairs) if pairs else None,
        "exploratory_exact_mcnemar_p": p_value if len(pairs)==n else None,
        "receipt_complete_pairs": len(fully_priced),
        "ratio_of_total_costs_on_receipt_complete_pairs_only": ratio,
        "mean_calls_on_terminal_pairs": {arm:mean(p[f"calls_{arm}"] for p in pairs) if pairs else None for arm in counts},
        "known_subtotals_on_terminal_pairs_usd": confirmed, "missing_receipts_on_terminal_pairs": missing,
        "break_even_unknown_C_minus_A_usd_on_terminal_pairs": confirmed["A"]-confirmed["C"] if pairs else None,
        "overall_price_reduction": 1-ratio if len(fully_priced)==n and ratio is not None else None,
        "pairs": pairs,
    }
