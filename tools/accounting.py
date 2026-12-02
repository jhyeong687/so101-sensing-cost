"""Episode-level estimates in USD. Store provider billing and estimates separately."""
from decimal import Decimal


def estimate_call(usage, rates):
    """Homogeneous text/image input billing; separately priced modalities require separate items.

    All three rates are USD per million tokens from the run's rate card.
    Missing provider usage stays unknown. Output may already contain reasoning tokens.
    """
    if usage is None or rates is None:
        return None
    counts = [usage.get(k) for k in ("input", "cached_input", "output")]
    if any(n is None for n in counts):
        return None
    if any(type(n) is not int or n < 0 for n in counts):
        raise ValueError("Token counts must be nonnegative integers")
    input_tokens, cached, output = counts
    if cached > input_tokens:
        raise ValueError("Cached input exceeds input")
    write = usage.get("cache_write_input", 0 if "cache_write" not in rates else None)
    if write is None:
        return None
    if type(write) is not int or write < 0 or cached + write > input_tokens:
        raise ValueError("Cache reads and writes must be disjoint subsets of input")
    if write and "cache_write" not in rates:
        return None
    quantities = (input_tokens - cached - write, cached, write, output)
    prices = [Decimal(str(rate)) for rate in (rates["input"], rates["cached_input"],
                                               rates.get("cache_write", 0), rates["output"])]
    if any(not p.is_finite() or p < 0 for p in prices):
        raise ValueError("Invalid USD rate")
    return sum(n * p for n, p in zip(quantities, prices)) / 1_000_000


def summarize(episodes):
    """One row per started episode. Repeated attempts in an episode stay in its calls."""
    if not episodes:
        raise ValueError("No episodes")
    costs = []
    wins = 0
    for ep in episodes:
        if ep["outcome"] not in ("success", "failed", "timeout", "infrastructure_error"):
            raise ValueError("Only terminal episodes can be summarized")
        wins += ep["outcome"] == "success"
        items = [estimate_call(c.get("usage"), c.get("rates")) for c in ep["calls"]]
        costs.append(None if None in items else sum(items, Decimal(0)))
    complete = sum(c is not None for c in costs)
    total = sum((c for c in costs if c is not None), Decimal(0))
    return {"episodes": len(episodes), "successes": wins, "success_rate": wins / len(episodes),
            "cost_complete_episodes": complete,
            "mean_estimated_usd": total / len(episodes) if complete == len(episodes) else None,
            "estimated_usd_per_success": total / wins if wins and complete == len(episodes) else None}
