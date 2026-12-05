"""Score hot entry from independently replayed temperature and first immersion."""
import argparse
import hashlib
import json

from analyze import CURRENT, HERE, lines, registration, write_csv


def entry_input(folder, wet):
    """Read the actual request that initiated the first contact, before executing its command."""
    fields = dict(entry_call=None, entry_command=None, entry_prompt_sha256=None,
                  latest_supplied_thermal_s=None, latest_supplied_roi_C=None,
                  supplied_thermal_age_at_contact_s=None, supplied_thermal_origin=None)
    if wet is None:
        return fields
    turns = lines(folder/"turns.jsonl")
    contacts = [t for t in turns if t["simulation_before_s"] < wet - 1e-7
                and t["simulation_after_s"] >= wet - 1e-7]
    if len(contacts) != 1:
        raise ValueError(f"No unique first-entry command for {folder.name} at {wet}")
    turn, = contacts
    index = turn["index"]
    request = json.loads((folder/f"prompt-{index:03}.json").read_bytes())
    wire = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()
    if hashlib.sha256(wire).hexdigest() != turn["prompt_sha256"]:
        raise ValueError(f"Reconstructed request mismatch at {folder.name}, call {index}")
    fields.update(entry_call=index, entry_command=turn["action"]["skill"], entry_prompt_sha256=turn["prompt_sha256"])
    observations = [("history", r["observation"]) for r in request["earlier_public_turns"]]
    observations.append(("latest", request["latest_observation"]))
    samples = {}
    for origin, obs in observations:
        sample = obs.get("sensors", {}).get("thermal", {})
        if "attachment" not in sample:
            continue
        slot = sample["attachment"] - 1
        image = folder/turn["image_files"][slot]
        if hashlib.sha256(image.read_bytes()).hexdigest() != turn["image_sha256"][slot]:
            raise ValueError(f"Thermal attachment mismatch at {folder.name}, call {index}")
        samples[sample["t_s"]] = (origin, sample)
    if samples:
        t = max(samples)
        if t > turn["simulation_before_s"] + 1e-7:
            raise ValueError(f"Thermal input from the future at {folder.name}, call {index}")
        origin, sample = samples[t]
        fields.update(latest_supplied_thermal_s=t, latest_supplied_roi_C=sample.get("cup_surface_roi_median_C"),
                      supplied_thermal_age_at_contact_s=round(wet-t, 6), supplied_thermal_origin=origin)
    return fields


def score():
    rows=[]
    for item in registration():
        if item["task"]!="thermal_window": continue
        case=item["seed"]+"-"+item["arm"]
        path=CURRENT/"films"/"thermal_window"/case/"record.json"
        if not path.is_file(): continue
        endpoint=json.loads(path.read_bytes())["endpoint"]
        if endpoint["recorded_outcome"]=="infrastructure_error":continue
        d=endpoint["diagnostics"]
        crossed,wet,temp=(d["true_first_crossing_s"],d["first_wet_s"],d["simulated_surface_C_at_first_wet"])
        wet_if_hot=(wet is not None and temp>=34 and wet<=12 and d["longest_dip_s"]>=.5-1e-9)
        original=endpoint["recorded_outcome"]=="success"
        rows.append(dict(seed=item["seed"],arm=item["arm"],fixture=item["fixture"],registered_success=original,
                         true_first_crossing_s=crossed,first_wet_s=wet,temperature_at_first_wet_C=temp,
                         longest_dip_s=d["longest_dip_s"],correct_dry=(crossed is None and wet is None and original),
                         hot_entry=(crossed is not None and wet_if_hot),
                         stricter_success=original and ((wet is None) if crossed is None else wet_if_hot),
                         **entry_input(CURRENT/"thermal_window"/case, wet)))
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save",action="store_true")
    args=parser.parse_args()
    rows=score()
    for subset in ([r for r in rows if r["true_first_crossing_s"] is not None],
                   [r for r in rows if r["true_first_crossing_s"] is None]):
        print(len(subset),sum(r["registered_success"] for r in subset),sum(r["stricter_success"] for r in subset))
    if args.save:
        if len(rows)!=18:
            raise SystemExit("Thermal replays pending")
        write_csv(HERE/"temperature-at-entry.csv",rows)
