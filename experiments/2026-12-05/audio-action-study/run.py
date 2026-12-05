"""Run the bench-only proof-grip study. Use --commission for the single separate fixture."""
import argparse
import csv
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

import mujoco as mj
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ENCODING = HERE.parent / "encoding-study"
sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import smoothstep, write_pcm24
from can_shell import CanShell
from kinematics import set_jaw_gap, solve_ik
from pilot import EpisodeKey, reset
from sensors import AudioMic, read_taxels

SEEDS = tuple(range(2026190100, 2026190106))
STIFFNESS = (520, 6000)
MODES = ("coherent", "shell_muted", "other_layout", "always_hold", "always_release")
RULE = json.loads((ENCODING / "posthoc-frequency/audit.json").read_bytes())["locked_rules"]["both_shell_bands"]
PROBE_TICKS, TOTAL_TICKS = 4500, 6000
FREQ = np.fft.rfftfreq(512, 1 / 48_000)


def acoustic_evidence(samples):
    # The same per-window spectrogram quantization as the archived decoder.
    scores = []
    for block in samples.reshape(9, 12000):
        frames = np.lib.stride_tricks.sliding_window_view(block, 512)[::128]
        spec = abs(np.fft.rfft(frames * np.hanning(512), axis=-1)) / 128
        db = 20 * np.log10(np.maximum(spec, 1e-8))
        quantized = np.uint8(np.clip((db + 100) / 100, 0, 1) * 255)
        peaks = quantized.max(axis=0).astype(float) * 100 / 255 - 100
        scores.append(min(peaks[abs(FREQ - c) <= 150].max() for c in (1410, 2670)))
    return float(max(scores))


def digest(x):
    return hashlib.sha256(np.ascontiguousarray(x).tobytes()).hexdigest()


def mic_path(seed, stiffness):
    return HERE / "wav" / f"{seed}-{stiffness}-probe.wav"


def donor_pcm(path):
    import wave
    with wave.open(str(path)) as wav:
        assert (wav.getsampwidth(), wav.getnchannels(), wav.getframerate()) == (3, 1, 48_000)
        x = np.frombuffer(wav.readframes(wav.getnframes()), np.uint8).reshape(-1, 3).astype(np.int32)
    pcm = (x[:, 0] | x[:, 1] << 8 | x[:, 2] << 16) - ((x[:, 2] >> 7) << 24)
    return (pcm / (2**23 - 1)).astype(np.float32)


def simulate(job):
    seed, stiffness, mode, donor = job
    model, data = reset(EpisodeKey(seed, "thermal_only", "open", "can"))
    model.opt.timestep = .0005
    shell = CanShell(model)
    model.jnt_stiffness[shell.springs[0]] = stiffness
    xy = data.body("canister_1").xpos[:2].copy()
    hi = solve_ik(model, data, [*xy, .075], -15)
    low = solve_ik(model, data, [*xy, .022], -9)
    data.qpos[:5] = hi
    data.ctrl[:5] = hi
    set_jaw_gap(model, data, 65)
    data.qpos[5:7] = data.ctrl[5:7]
    mj.mj_forward(model, data)
    noise = int(np.random.SeedSequence([seed, 787]).generate_state(1)[0])
    mic = AudioMic(model, noise)
    muted = AudioMic(model, noise)
    pcm = np.empty((PROBE_TICKS, mic.count), np.float32)
    mute = np.empty_like(pcm)
    score = None
    start_time = float(data.time)
    for i in range(TOTAL_TICKS):
        t = i * model.opt.timestep
        a = smoothstep((t-.15)/.7)
        data.ctrl[:5] = (1-a)*hi + a*low
        gap = 65 - 43*smoothstep((t-1.05)/.8)
        if i == PROBE_TICKS:
            damage = int(shell.count[0])
            state_hash = digest(np.r_[data.qpos, data.qvel, model.qpos_spring[shell.addresses[0]]])
            mic_hash = digest(pcm)
            if mode in ("prerecord", "commission"):
                recording = pcm.ravel()
            elif mode == "other_layout":
                recording = donor_pcm(mic_path(*donor))
            elif mode == "coherent":
                recording = pcm.ravel()
            elif mode == "shell_muted":
                recording = mute.ravel()
            else:
                recording = None
            if recording is not None:
                recording = np.rint(np.clip(recording, -1, 1) * (2**23 - 1)) / (2**23 - 1)
                score = acoustic_evidence(recording)
                release = score >= RULE["threshold_dBFS"]
            else:
                release = mode == "always_release"
            if mode == "prerecord":
                write_pcm24(mic_path(seed, stiffness), pcm.ravel())
                if seed == SEEDS[0]:
                    write_pcm24(HERE / "wav" / f"{seed}-{stiffness}-shell-muted.wav", mute.ravel())
                return dict(seed=seed, stiffness=stiffness, state_sha256=state_hash, mic_sha256=mic_hash)
        if i >= PROBE_TICKS and release:
            gap = 22 + 43*smoothstep((t-2.25)/.35)
        set_jaw_gap(model, data, gap)
        mj.mj_step(model, data)
        mj.mj_forward(model, data)
        if abs(data.time - start_time - (i+1)*model.opt.timestep) > 1e-8 or not np.isfinite(data.qpos).all():
            raise ValueError(f'Unstable physics at step {i+1}')
        hits = shell.update(data)
        if i < PROBE_TICKS:
            pcm[i] = mic.sample_step(data, hits)
            mute[i] = muted.sample_step(data, ())
    jaw_mm = float(82.414 - 1000 * sum(data.qpos[5:7]))
    forces = np.maximum(0, read_taxels(model, data)[:, :, 2]).sum(axis=1)
    safely_open = bool(jaw_mm >= 50 and max(forces) < .05)
    intact_and_held = bool(shell.count[0] == 0 and min(forces) > .10)
    return dict(seed=seed, stiffness=stiffness, mode=mode, donor_seed=donor[0] if donor else None,
                donor_stiffness=donor[1] if donor else None, score_dBFS=score, action="release" if release else "hold",
                yielded_sectors_at_gate=damage, yielded_sectors_final=int(shell.count[0]),
                residual_set_mm=float(1000 * max(model.qpos_spring[shell.addresses[0]])),
                actual_final_gap_mm=jaw_mm, final_left_N=float(forces[0]), final_right_N=float(forces[1]),
                passed=int(safely_open if damage else intact_and_held), state_sha256=state_hash, mic_sha256=mic_hash)


def write_rows(name, rows):
    with (HERE / name).open("w", newline="") as out:
        writer = csv.DictWriter(out, rows[0])
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commission", action="store_true")
    args = parser.parse_args()
    if args.commission:
        rows = [simulate((2026190000, stiffness, "commission", None)) for stiffness in STIFFNESS]
        write_rows("commission.csv", rows)
        print([(r["stiffness"], r["yielded_sectors_at_gate"], r["action"], r["actual_final_gap_mm"],r["passed"]) for r in rows])
        return
    (HERE / "wav").mkdir(exist_ok=True)
    worlds = list(product(SEEDS, STIFFNESS))
    jobs = []
    for seed, stiffness in worlds:
        i, m = SEEDS.index(seed), STIFFNESS.index(stiffness)
        donor = (SEEDS[(i+1) % len(SEEDS)], STIFFNESS[m ^ (i % 2)])
        jobs.extend((seed, stiffness, mode, donor if mode == "other_layout" else None) for mode in MODES)
    with ProcessPoolExecutor(2) as workers:
        prefixes = list(workers.map(simulate, [(s,k,"prerecord",None) for s,k in worlds]))
        decisions = list(workers.map(simulate, jobs))
    expected = {(r["seed"],r["stiffness"]):r for r in prefixes}
    for r in decisions:
        prefix = expected[r["seed"],r["stiffness"]]
        assert all(r[k] == prefix[k] for k in ("state_sha256","mic_sha256"))
    write_rows("decisions.csv", decisions)
    scores = []
    for mode in MODES:
        rows = [r for r in decisions if r["mode"] == mode]
        damaged = [r for r in rows if r["yielded_sectors_at_gate"]]
        intact = [r for r in rows if not r["yielded_sectors_at_gate"]]
        scores.append(dict(mode=mode, worlds=len(rows), passed=sum(r["passed"] for r in rows), damaged=len(damaged),
                           damaged_safely_released=sum(r["passed"] for r in damaged), intact=len(intact),
                           intact_held=sum(r["passed"] for r in intact)))
    write_rows("scores.csv", scores)
    sources = (HERE / "protocol.md", HERE / "run.py", ENCODING / "posthoc-frequency/audit.json",
               *(ROOT / "environment" / n for n in ("can_shell.py","sensors.py","can_scene.xml","kinematics.py","pilot.py")))
    audit = dict(purpose="independent development-only physics/feedback study", algorithm="frozen two-band threshold",
                 remote_calls=0, main_study_episodes=0, heldout_layouts=list(SEEDS), material_settings_N_per_m=STIFFNESS,
                 control_executions=len(decisions), independent_worlds=len(worlds), prerecords=len(prefixes),
                 physics_step_s=.0005, physical_gate_s=2.25, physical_end_s=3., mic_Hz=48000, decoder=RULE, mujoco_version=mj.__version__,
                 identical_prefix_hashes=True,
                 source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
                 wav_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((HERE / "wav").glob("*.wav"))})
    (HERE / "audit.json").write_text(json.dumps(audit, indent=2)+"\n")
    print(scores)


if __name__ == "__main__":
    main()
