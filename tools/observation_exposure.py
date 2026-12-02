"""Describe the observation bytes in the latest and history slots of an actual model request."""
RAW_KEYS = {"attachment", "xyz_N", "nonzero_index_Fx_Fy_Fz_N"}


def exposure(packet, seen):
    latest = packet["latest_observation"].get("sensors", {})
    new, repeated = {}, {}
    for name, sample in latest.items():
        timestamp = sample["t_s"]
        (repeated if (name, timestamp) in seen else new)[name] = timestamp
        seen.add((name, timestamp))
    history = {}
    for turn in packet["earlier_public_turns"]:
        for name, sample in turn["observation"].get("sensors", {}).items():
            if RAW_KEYS.intersection(sample):
                history.setdefault(name, []).append(sample["t_s"])
    return dict(new_sample_times_s=new, repeated_sample_times_s=repeated, history_raw_times_s=history)
