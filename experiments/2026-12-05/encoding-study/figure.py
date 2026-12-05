"""Render the measured control comparison for the paper and the project page."""
import csv
import json
from pathlib import Path
import wave

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent


def read_wave(name):
    with wave.open(str(HERE / name)) as wav:
        assert wav.getsampwidth() == 3 and wav.getnchannels() == 1
        b = np.frombuffer(wav.readframes(wav.getnframes()), np.uint8).reshape(-1, 3).astype(np.int32)
        pcm = b[:,0] + (b[:,1] << 8) + (b[:,2] << 16)
        pcm = ((pcm ^ 0x800000) - 0x800000) / 2**23
        return np.arange(len(pcm))/wav.getframerate(), pcm


def main():
    with (HERE / "scores.csv").open() as f:
        scores = list(csv.DictReader(f))
    with (HERE / "windows.csv").open() as f:
        seed = json.loads((HERE / "run.json").read_text())["held_out_seeds"][0]
        example = [r for r in csv.DictReader(f) if int(r["seed"]) == seed and r["grip"] == "strong"]
    onsets = [float(t) for r in example for t in r["event_times_s"].split("|") if t]
    t, coherent = read_wave("heldout-strong-mic.wav")
    _, no_shell = read_wave("heldout-strong-no-shell.wav")
    colors = {"coherent": "#00716D", "shell_muted": "#BC6434", "other_scene_same_grip_and_time": "#593D86"}
    modes = list(colors)
    labels = ["Aligned", "Shell sound removed", "Other scene"]
    series = [("audio_png", "Spectrogram"), ("audio_bands", "Eight audio bands"),
              ("touch_sparse", "Sparse taxels"), ("touch_summary", "Pad summary")]
    fig = plt.figure(figsize=(9.4, 5.2), layout="constrained")
    gs = fig.add_gridspec(2, 2, height_ratios=[1.18, 1.0])
    top = fig.add_subplot(gs[0, :])
    for sig, color, label in [(coherent, colors["coherent"], "Recorded signal"),
                              (no_shell, colors["shell_muted"], "Same motion, shell sound removed")]:
        blocks = sig.reshape(-1, 240)
        top.fill_between(t.reshape(-1, 240)[:,0], blocks.min(axis=1), blocks.max(axis=1),
                         lw=.6, color=color, alpha=.66, label=label)
    for i, event in enumerate(onsets):
        top.axvline(event, color="#3B3942", lw=1.15, ls=":", label="Simulated shell yield" if i==0 else None)
    top.set(title="Paired recordings from one held-out pinch", xlabel="Simulation time (s)",
            ylabel="Amplitude (FS)", xlim=(0, 3.5))
    top.legend(loc="upper left", ncol=3, fontsize=8, frameon=False)
    for col, metric, total, xlabel in ((0, "TP", 15, "Detected yield windows (out of 15)"),
                                      (1, "FP", 321, "False alerts (321 no-yield windows)")):
        ax = fig.add_subplot(gs[1, col])
        for j, (mode, label) in enumerate(zip(modes, labels)):
            rows = {r["representation"]:r for r in scores if r["control"]==mode}
            pts = [(i, int(rows[code][metric])) for i,(code, _) in enumerate(series) if code in rows]
            ax.scatter([v for i,v in pts], [i+.16*(j-1) for i,v in pts], marker=["o","x","^"][j], s=38,
                       color=colors[mode], label=label)
        ax.set(xticks=(0,5,10,15) if col == 0 else (0,10,20,30,40),
               xlim=(-.7,15.7) if col == 0 else (-2,42), xlabel=xlabel,
               yticks=range(len(series)), yticklabels=[s[1] for s in series] if col==0 else [],
               ylim=(len(series)-.5,-.5))
        ax.grid(axis="x", alpha=.25)
        if col == 0:
            ax.legend(loc="upper left", bbox_to_anchor=(-.02,-.30), ncol=3, frameon=False,
                      handlelength=1, columnspacing=1, fontsize=8)
    for ax in fig.axes:
        ax.spines[["top","right"]].set_visible(False)
    for fmt in ("pdf","png"):
        fig.savefig(HERE / ("yield-encoding." + fmt), dpi=165)
    plt.close(fig)


if __name__ == "__main__":
    main()
