"""Plot the recorded probe and physical outcome counts from the local study."""
import csv
import wave
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
modes = ["Coherent mic", "Shell term muted", "Other layout", "Always hold", "Always release"]


def levels(path):
    with wave.open(str(path)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.uint8).reshape(-1,3).astype(np.int32)
        samples = ((a[:,0] | a[:,1]<<8 | a[:,2]<<16) - ((a[:,2] >> 7)<<24)) / (2**23-1)
        return abs(samples.reshape(-1, 240)).max(axis=1)


def main():
    with (HERE / "scores.csv").open() as f:
        rows = list(csv.DictReader(f))
    fig, (left,right) = plt.subplots(1,2,figsize=(9,3.3),layout="constrained",gridspec_kw={"width_ratios":[1.1,1]})
    colors = ("#186c72","#ba6433")
    for i,stiffness in enumerate((520,6000)):
        env = levels(HERE / "wav" / f"2026190100-{stiffness}-probe.wav")
        time = (np.arange(len(env))+.5)*.005
        left.plot(time, env, color=colors[i], lw=1.2, label=f"{stiffness:,} N/m")
    left.axvline(2.25, ls=":", color="#444", lw=1)
    left.set(xlabel="Probe time (s)", ylabel="Peak |waveform| per 5 ms (FS)",
             title="Same layout and commanded grip",xlim=(0,2.31))
    left.legend(frameon=False, loc="upper left")
    for i,row in enumerate(rows):
        damaged = int(row["damaged_safely_released"])
        intact = int(row["intact_held"])
        right.barh(i,damaged,color=colors[0],height=.58)
        right.barh(i,intact,left=damaged,color=colors[1],height=.58)
        right.text(damaged+intact+.15,i,f"{damaged+intact}/{row['worlds']}",va="center",fontsize=8)
    right.set(yticks=np.arange(len(rows)),yticklabels=modes,xticks=(0,3,6,9,12),xlim=(0,14.4),
              xlabel="Worlds passing the physical checks",title="Action after listening")
    right.invert_yaxis()
    right.legend(handles=[Patch(color=colors[0],label="Yielded, released"),Patch(color=colors[1],label="Intact, held")],
                 loc="upper left",bbox_to_anchor=(0,-.21),ncol=2,frameon=False,fontsize=8)
    for ax in (left,right):
        ax.spines[["top","right"]].set_visible(False)
    for ext in ("pdf","png"):
        fig.savefig(HERE / ("audio-action."+ext),dpi=195)


if __name__ == "__main__":
    main()
