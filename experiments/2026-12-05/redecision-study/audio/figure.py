"""Render the measured signal and counted redecisions from the two-load experiment."""
import csv
import wave
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE=Path(__file__).resolve().parent


def main():
    with (HERE/"scores.csv").open() as f:
        rows=list(csv.DictReader(f))
    source=HERE/"wav/2026191100-800-22.wav"
    with wave.open(str(source)) as f:
        x=np.frombuffer(f.readframes(f.getnframes()),np.uint8).reshape(-1,3).astype(np.int32)
    samples=((x[:,0] | x[:,1]<<8 | x[:,2]<<16)-((x[:,2]>>7)<<24))/(2**23-1)
    values=np.max(abs(samples.reshape(-1,240)),axis=1)
    t=(np.arange(len(values))+.5)*.005
    fig,(a,b)=plt.subplots(1,2,figsize=(10,3.5),layout="constrained",gridspec_kw={"width_ratios":[1.2,1]})
    a.axvspan(1,2.25,color="#cbdbea",alpha=.65,label="First observation")
    a.axvspan(2.25,3.5,color="#b4d9c0",alpha=.65,label="Fresh observation")
    a.plot(t,values,color="#315665",lw=1.4)
    for time in (2.25,3.5):
        a.axvline(time,ls="--",color="#52635c",lw=1)
    a.set(xlabel="Physical time (s)",ylabel="Peak |waveform| per 5 ms (FS)",title="Two windows for the same can",xlim=(0,4.15))
    a.legend(frameon=False,fontsize=8,loc="upper left")
    y=np.arange(len(rows))
    for col,offset,color,label in (("correctly_switched",-.15,"#347461","Correct releases after yield"),("false_switches",.15,"#c8683a","False releases on intact cans")):
        counts=[int(r[col]) for r in rows]
        b.barh(y+offset,counts,height=.25,color=color,label=label)
        for yi,n in zip(y+offset,counts): b.text(n+.09,yi,str(n),va="center",fontsize=8)
    b.set(yticks=y,yticklabels=["Fresh audio","Lock first decision","Replay first window","Other layout"],
          xlabel="Number of physical conditions",title="Reconsidering a correct initial hold",xlim=(0,max(4,*[int(r['false_switches']) for r in rows])+1.4))
    b.invert_yaxis()
    b.legend(frameon=False,loc="upper left",bbox_to_anchor=(-.03,-.19),fontsize=8)
    for ax in (a,b): ax.spines[["top","right"]].set_visible(False)
    for extension in ("pdf","png"):
        fig.savefig(HERE/("two-observations."+extension),dpi=190)


if __name__=="__main__":
    main()
