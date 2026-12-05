"""Paired simulated pinches. Calibrate a one-feature decoder on development scenes, freeze, evaluate new scenes."""
import argparse
import csv
import hashlib
import io
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import smoothstep, write_pcm24
from can_shell import CanShell
from kinematics import set_jaw_gap, solve_ik
from pilot import EpisodeKey, reset
from sensors import AUDIO_HZ, AudioMic, read_taxels

TICKS_PER_WINDOW = 125
WINDOWS = 14
SEEDS = list(range(2026180000, 2026180020))
SPLIT = 8
BANDS = np.array([0, 500, 1000, 2000, 4000, 8000, 12000, 18000, 24001])
FREQ = np.fft.rfftfreq(512, 1/AUDIO_HZ)
REPRESENTATIONS = ("audio_png", "audio_bands", "touch_dense", "touch_sparse", "touch_summary")


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def audio_code(wav):
    # Identical windowing, orientation and 8-bit dB rendering to Bench.packet("audio").
    chunks = np.lib.stride_tricks.sliding_window_view(wav, 512)[::128]
    spec = np.abs(np.fft.rfft(chunks * np.hanning(512), axis=-1)).T / 128
    db = 20 * np.log10(np.maximum(spec, 1e-8))
    pixels = np.uint8(np.clip((db[::-1] + 100.) / 100., 0., 1.) * 255)
    stream = io.BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG")
    per_bin = pixels[::-1].max(axis=1).astype(float) * (100/255) - 100.
    band = np.array([round(per_bin[(FREQ >= lo) & (FREQ < hi)].max(), 1)
                     for lo, hi in zip(BANDS[:-1], BANDS[1:])])
    return per_bin, band, len(stream.getvalue()), len(packed({"peak_dBFS": band.tolist()}))


def touch_code(force):
    force = force.round(4)
    sparse = [[[i, *v.tolist()] for i, v in enumerate(pad) if np.any(v)] for pad in force]
    decoded = np.zeros_like(force)
    for side, pad in enumerate(sparse):
        for i, *v in pad:
            decoded[side, i] = v
    assert np.array_equal(decoded, force)
    summary = np.column_stack((force.sum(axis=1), force[:, :, 2].max(axis=1),
                               np.count_nonzero(np.any(force != 0, axis=2), axis=1))).round(4)
    sizes = [len(packed([{"xyz_N": pad.tolist()} for pad in force])),
             len(packed([{"taxel_count": len(force[i]), "nonzero_index_Fx_Fy_Fz_N": pad}
                         for i, pad in enumerate(sparse)])),
             len(packed({"sum_Fxyz_N_peak_Fz_N_active_count_LR": summary.tolist()}))]
    return force.ravel(), summary.ravel(), sizes


def episode(params):
    seed, grip = params
    key = EpisodeKey(seed, "thermal_only", "open", "can")
    m, d = reset(key)
    assert m.opt.timestep == .002
    xy = d.body("canister_1").xpos[:2].copy()
    hi = solve_ik(m, d, [*xy, .075], -15)
    low = solve_ik(m, d, [*xy, .022], -9)
    d.qpos[:5] = hi
    d.ctrl[:5] = hi
    set_jaw_gap(m, d, 65)
    d.qpos[5:7] = d.ctrl[5:7]
    mj.mj_forward(m, d)
    rng = np.random.default_rng([seed, 37])
    start = rng.uniform(.91, 1.32)
    duration = rng.uniform(.61, .94)
    gap_offset = rng.uniform(-.7, .7)
    gap = (22 if grip == "strong" else 26) + gap_offset
    noise_seed = int(np.random.SeedSequence([seed, 787]).generate_state(1)[0])
    natural, removed = AudioMic(m, noise_seed), AudioMic(m, noise_seed)
    shell = CanShell(m)
    n = TICKS_PER_WINDOW * WINDOWS
    waves = np.empty((2, n, natural.count), np.float32)
    events, tactile = [], []
    for i in range(n):
        t = i * m.opt.timestep
        arm = smoothstep((t - .15) / .7)
        d.ctrl[:5] = (1-arm)*hi + arm*low
        jaw = smoothstep((t-start)/duration) - smoothstep((t-2.49)/.68)
        set_jaw_gap(m, d, 65 - (65-gap)*jaw)
        mj.mj_step(m, d)
        mj.mj_forward(m, d)
        hits = shell.update(d)
        if hits:
            events.append((i, len(hits)))
        waves[0, i] = natural.sample_step(d, hits)
        waves[1, i] = removed.sample_step(d, ())
        if (i+1) % TICKS_PER_WINDOW == 0:
            tactile.append(read_taxels(m, d))
    first = events[0][0] if events else n
    assert np.array_equal(waves[0, :first], waves[1, :first])
    difference = np.max(np.abs(waves[0]-waves[1]))
    assert bool(events) == (difference > 0)
    if seed == SEEDS[SPLIT] and grip == "strong":
        write_pcm24(HERE / "heldout-strong-mic.wav", waves[0].ravel())
        write_pcm24(HERE / "heldout-strong-no-shell.wav", waves[1].ravel())
    out = []
    for w in range(WINDOWS):
        scores = {}
        sizes = {}
        for mode, wave in enumerate(("coherent", "shell_muted")):
            pcm = waves[mode, w*TICKS_PER_WINDOW:(w+1)*TICKS_PER_WINDOW].ravel()
            bins, bands, png_size, band_size = audio_code(pcm)
            scores["audio_png_" + wave] = bins
            scores["audio_bands_" + wave] = bands
            if mode == 0:
                sizes.update(audio_png=png_size, audio_bands=band_size)
        dense, summary, tsizes = touch_code(tactile[w])
        for name, vec, size in zip(REPRESENTATIONS[2:], (dense, dense, summary), tsizes):
            scores[name] = vec
            sizes[name] = size
        within = [(i, k) for i, k in events if i//TICKS_PER_WINDOW == w]
        events_s = "|".join(f"{(i+1)*m.opt.timestep:.3f}" for i, _ in within)
        out.append(({"seed": seed, "grip": grip, "window": w, "end_s": (w+1)*.25, "gap_mm": round(gap, 5),
                     "close_start_s": round(start, 5), "close_duration_s": round(duration, 5),
                     "new_yield": int(bool(within)), "yielded_sectors": sum(k for _, k in within),
                     "event_times_s": events_s, "split": "calibration" if seed < SEEDS[SPLIT] else "held_out"},
                    scores, sizes))
    return out


def best_stump(x, y):
    # Maximize balanced accuracy; sorted original index / first threshold / rising orientation break ties.
    positive_total = np.count_nonzero(y)
    negative_total = len(y) - positive_total
    best_score, best = -1., None
    for dim in range(x.shape[1]):
        v = x[:, dim]
        for sign in (1, -1):
            vv = sign * v
            thresholds = np.unique(vv)
            if len(thresholds) < 2:
                continue
            thresholds = (thresholds[1:] + thresholds[:-1]) / 2
            pred = vv[:, None] >= thresholds
            tpr = pred[y].sum(axis=0)/positive_total
            tnr = (~pred[~y]).sum(axis=0)/negative_total
            ba = (tpr+tnr)/2
            j = int(ba.argmax())
            if ba[j] > best_score:
                best_score = float(ba[j])
                best = int(dim), sign, float(thresholds[j])
    if best is None:
        raise ValueError("No calibration feature varied")
    return best


def classify(x, rule):
    i,s,t = rule
    return s*x[:,i] >= t


def counts(y, pred):
    tp, tn = int((y & pred).sum()), int((~y & ~pred).sum())
    fp, fn = int((~y & pred).sum()), int((y & ~pred).sum())
    return dict(TP=tp, FN=fn, FP=fp, TN=tn,
                balanced_accuracy=round((tp/(tp+fn) + tn/(tn+fp))/2, 4),
                precision=round(tp/(tp+fp), 4) if tp+fp else None)


def write_rows(name, rows):
    with (HERE / name).open("w", newline="") as out:
        writer = csv.DictWriter(out, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=2)
    args = parser.parse_args()
    configs = [(s, g) for s in SEEDS for g in ("weak", "strong")]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        records = [r for group in pool.map(episode, configs) for r in group]
    meta = [r[0] for r in records]
    y = np.array([r["new_yield"] for r in meta], bool)
    training = np.array([r["split"] == "calibration" for r in meta])
    test = ~training
    assert set(r["seed"] for r in meta if r["split"]=="calibration").isdisjoint(r["seed"] for r in meta if r["split"]=="held_out")
    arrays = {k: np.stack([r[1][k] for r in records]) for k in records[0][1]}
    size = {name: np.array([r[2][name] for r in records]) for name in REPRESENTATIONS}
    lookup = {(r["seed"], r["grip"], r["window"]):i for i,r in enumerate(meta)}
    index = []
    for r in meta:
        split = SEEDS[:SPLIT] if r["split"] == "calibration" else SEEDS[SPLIT:]
        donor = split[(split.index(r["seed"])+1) % len(split)]
        index.append(lookup[donor,r["grip"],r["window"]])
    scores, metrics, rules = [], [], {}
    for rep in REPRESENTATIONS:
        is_audio = rep.startswith("audio")
        coherent = arrays[rep + "_coherent" if is_audio else rep]
        rule = best_stump(coherent[training], y[training])
        rules[rep] = dict(feature=rule[0], sign=rule[1], threshold=rule[2])
        modes = {"coherent": coherent, "other_scene_same_grip_and_time": coherent[index]}
        if is_audio:
            modes["shell_muted"] = arrays[rep+"_shell_muted"]
            modes["silence"] = np.full_like(coherent, -100.)
        for mode, arr in modes.items():
            predicted = classify(arr, rule)
            results = counts(y[test], predicted[test])
            metrics.append({"representation": rep, "control": mode, "n_windows": int(test.sum()),
                            "payload_bytes_median_coherent": float(np.median(size[rep][test])),
                            **results})
            for j in np.flatnonzero(test):
                scores.append(dict(seed=meta[j]["seed"],grip=meta[j]["grip"],window=meta[j]["window"],
                                   representation=rep,control=mode,y=int(y[j]),prediction=int(predicted[j])))
    assert rules["touch_sparse"] == rules["touch_dense"]
    for j, row in enumerate(meta):
        row.update({name+"_bytes":int(sizes[j]) for name,sizes in size.items()})
    write_rows("windows.csv", meta)
    write_rows("decisions.csv", scores)
    write_rows("scores.csv", metrics)
    np.savez_compressed(HERE/"features.npz", **arrays)
    report = {"split_unit":"entire scene incl. both grip trials", "calibration_seeds": SEEDS[:SPLIT],
              "held_out_seeds": SEEDS[SPLIT:], "simulated_pinches": len(configs),
              "calibration_positive_windows": int(y[training].sum()), "test_positive_windows": int(y[test].sum()),
              "held_out_windows": int(test.sum()), "held_out_seed_count": len(SEEDS)-SPLIT,
              "donor_positive_label_overlap": int((y[test] & y[index][test]).sum()),
              "agent_or_hardware_runs": 0, "rules": rules,
              "source_sha256": {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
                [Path(__file__), *(ROOT/"environment"/s for s in ["sensors.py","can_shell.py","can_scene.xml","pilot_console.py"])]}}
    (HERE/"run.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)
    for row in metrics: print(row)


if __name__ == "__main__":
    main()
