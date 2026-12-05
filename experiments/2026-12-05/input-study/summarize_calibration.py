"""Verify actual randomized calibration receipts and compare each to its matched empty request."""
import base64
import hashlib
import json
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from statistics import median

from calibrate import VARIANTS, schedule
from measure import write_csv
from subscription_usage import RUN, SCHEMA, per_call


def digest(data):
    return hashlib.sha256(data).hexdigest()


def summarize():
    trials, _ = schedule()
    rows = []
    grouped = defaultdict(dict)
    for registered, request in trials:
        directory = RUN / f"trial-{registered['order']:03d}"
        submitted = json.loads((directory / "attempt.json").read_bytes())
        result = json.loads((directory / "result.json").read_bytes())
        receipt = result["receipt"]
        if (not result["valid"] or receipt.get("type") != "turn.completed" or
                result["action"] != {"ack": "received"} or result["usage"] != receipt["usage"]):
            raise ValueError(f"Incomplete model response in {directory}")
        parts = request["input"][0]["content"]
        prompt_hash = digest(parts[0]["text"].encode())
        image_hashes = [digest(base64.b64decode(p["image_url"].split(",", 1)[1], validate=True))
                        for p in parts[1:]]
        expected = {**registered, "cli_prompt_sha256": prompt_hash, "image_sha256": image_hashes}
        if any(submitted[k] != v or result[k] != v for k, v in expected.items()):
            raise ValueError(f"Mismatch against the frozen stimulus in {directory}")
        usage = receipt["usage"]
        price = per_call(usage)
        utc_s = (datetime.fromisoformat(result["finished_utc"]) -
                 datetime.fromisoformat(submitted["submitted_utc"])).total_seconds()
        if price is None or price != Decimal(result["api_rate_estimate_usd"]) or utc_s < 0:
            raise ValueError(f"Invalid receipt, price or timestamp in {directory}")
        row = dict(order=registered["order"], task=registered["task"], case=registered["source_case"],
                   call=registered["call"], phase=registered["phase"], variant=registered["variant"],
                   control_sha256=registered["control_sha256"], cli_prompt_sha256=prompt_hash,
                   image_sha256=" ".join(image_hashes), start_utc=submitted["submitted_utc"],
                   end_utc=result["finished_utc"], utc_interval_s=utc_s, wall_s=result["wall_s"],
                   input_tokens=usage["input_tokens"], cached_input_tokens=usage["cached_input_tokens"],
                   cache_write_input_tokens=usage["cache_write_input_tokens"], output_tokens=usage["output_tokens"],
                   estimated_usd=price, transport_codes=" ".join(result.get("transport_status_codes", [])))
        sensors = json.loads(parts[0]["text"])["latest_observation"]["sensors"]
        for pad in ("touch_left", "touch_right"):
            row[pad+"_active_taxels"] = (len(sensors[pad]["nonzero_index_Fx_Fy_Fz_N"])
                                         if pad in sensors else None)
        rows.append(row)
        grouped[(row["case"], row["call"])][row["variant"]] = row

    if len(rows) != 121 or len(grouped) != 11 or any(set(g) != set(VARIANTS) for g in grouped.values()):
        raise ValueError("Expected eleven complete paired contexts")
    for g in grouped.values():
        base = g["empty"]
        for row in g.values():
            if row["control_sha256"] != base["control_sha256"]:
                raise ValueError("Changed non-sensor context")
            for key in ("input_tokens", "wall_s", "estimated_usd"):
                row["delta_" + key] = row[key] - base[key]
    aggregates = []
    for variant in VARIANTS:
        group = [r for r in rows if r["variant"] == variant]
        report = dict(variant=variant, paired_contexts=len(group))
        for key in ("input_tokens", "delta_input_tokens", "wall_s", "delta_wall_s",
                    "estimated_usd", "delta_estimated_usd"):
            values = [r[key] for r in group]
            report[key + "_median"] = median(values)
            report[key + "_min"] = min(values)
            report[key + "_max"] = max(values)
        aggregates.append(report)
    return rows, aggregates


if __name__ == "__main__":
    actual = json.loads((RUN / "manifest.json").read_bytes())
    if actual["response_schema"] != SCHEMA:
        raise ValueError("Changed acknowledgment schema")
    rows, aggregates = summarize()
    write_csv("subscription-receipts.csv", rows)
    write_csv("subscription-marginals.csv", aggregates)
    print("Verified", len(rows), "model receipts across", len(aggregates), "input variants")
