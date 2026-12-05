"""Re-evaluate archived acoustic features with the diagnostic rules in protocol.md."""
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent
sys.path.insert(0, str(SOURCE))
from run import FREQ, best_stump, classify, counts


def read_table(path):
    with path.open(newline="") as file:
        return list(csv.DictReader(file))


def save_csv(path, rows):
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def project(data, probe):
    if probe in ("all_bins", "bins_above_500"):
        mask = FREQ >= (500 if probe == "bins_above_500" else 0)
        return data[:, mask], list(FREQ[mask])
    centers = {"shell_1410": (1410,), "shell_2670": (2670,), "both_shell_bands": (1410,2670),
               "both_off_mode_bands": (4100,6200)}[probe]
    maxima = [data[:, abs(FREQ-f) <= 150].max(axis=1) for f in centers]
    return np.min(maxima, axis=0)[:, None], ["lower_peak" if len(centers)>1 else "peak"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    meta = read_table(SOURCE/"windows.csv")
    original = read_table(SOURCE/"scores.csv")
    reported = json.loads((SOURCE/"run.json").read_bytes())
    modes = np.load(SOURCE/"features.npz")
    coherent = modes["audio_png_coherent"]
    assert coherent.shape == (560,257)
    y = np.array([bool(int(row["new_yield"])) for row in meta])
    test = np.array([row["split"] == "held_out" for row in meta])
    lookup = {(int(row["seed"]),row["grip"],int(row["window"])): i for i,row in enumerate(meta)}
    donor = []
    for row in meta:
        seeds = reported["held_out_seeds"] if row["split"]=="held_out" else reported["calibration_seeds"]
        i = seeds.index(int(row["seed"]))
        donor.append(lookup[seeds[(i+1) % len(seeds)], row["grip"], int(row["window"])])
    controls = {"coherent":coherent, "shell_muted":modes["audio_png_shell_muted"],
                "other_scene_same_grip_and_time":coherent[donor], "silence":np.full_like(coherent,-100)}
    scores, predictions, rules = [], [], {}
    for probe in ("all_bins", "bins_above_500", "shell_1410", "shell_2670", "both_shell_bands", "both_off_mode_bands"):
        x, labels = project(coherent, probe)
        rule = best_stump(x[~test], y[~test])
        rules[probe] = {"feature": labels[rule[0]], "sign": rule[1], "threshold_dBFS": rule[2]}
        for name, features in controls.items():
            px, _ = project(features, probe)
            pred = classify(px, rule)
            metric = counts(y[test], pred[test])
            scores.append(dict(probe=probe, control=name, **metric))
            if probe == "all_bins":
                baseline = next(r for r in original if r["representation"] == "audio_png" and r["control"] == name)
                assert all(metric[k] == int(baseline[k]) for k in ("TP","FN","FP","TN"))
            for j in np.where(test)[0]:
                predictions.append(dict(seed=meta[j]["seed"],grip=meta[j]["grip"],window=meta[j]["window"],
                                        probe=probe,control=name,actual=int(y[j]),prediction=int(pred[j])))
    save_csv(HERE/"scores.csv", scores)
    save_csv(HERE/"predictions.csv", predictions)
    report = {"type":"post_hoc_reanalysis_of_same_held_out_scenes", "new_simulator_trials":0,
              "calibration_scenes":len(reported["calibration_seeds"]),"held_out_scenes":len(reported["held_out_seeds"]),
              "test_positive":int(y[test].sum()), "test_negative":int((~y[test]).sum()),"locked_rules":rules,
              "input_hashes":{n:digest(SOURCE/n) for n in ("features.npz","windows.csv","run.json","scores.csv")},
              "protocol_sha256":digest(HERE/"protocol.md")}
    (HERE/"audit.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(rules,indent=2))
    print((HERE/"scores.csv").read_text())


if __name__ == "__main__":
    main()
