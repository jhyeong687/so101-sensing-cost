"""Score hot entry from independently replayed temperature and first immersion."""
import argparse
import json

from analyze import CURRENT, HERE, registration, write_csv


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
                         stricter_success=original and ((wet is None) if crossed is None else wet_if_hot)))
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
