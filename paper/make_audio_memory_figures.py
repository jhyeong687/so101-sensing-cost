"""Visualize the archived thin-can soundtrack and the frozen prompt replay."""
import csv
import hashlib
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from print_figure import publish_figure

PAPER = Path(__file__).resolve().parent
ROOT = PAPER.parent
WEB = ROOT / "docs/research"
DATA = ROOT / "experiments/2026-12-02/data"
CASE = ROOT / "docs/media/astra/study/can_transfer/2026130400-C"
INK, GREEN, BLUE, PALE = "#233547", "#517b18", "#2e7594", "#c9d2d8"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.right": False,
                     "axes.spines.top": False,"svg.hashsalt": "so101-20261202"})

def write_playback_axes(start, stop):
    # Read the plotted clip rectangles after constrained layout has finalized the SVG.
    svg = ET.parse(WEB / "figures/sound-contact.svg").getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    panels = []
    for number in (1, 2, 3):
        clipped = svg.find(f".//s:g[@id='axes_{number}']//*[@clip-path]", ns)
        clip_id = clipped.attrib["clip-path"][5:-1]
        rect = svg.find(f".//s:clipPath[@id='{clip_id}']/s:rect", ns)
        panels.append([float(rect.attrib[key]) for key in ("x", "y", "width", "height")])
    axes = {"viewBox": svg.attrib["viewBox"], "range_s": [start, stop], "panels": panels}
    (WEB / "data/sound-axes.json").write_text(json.dumps(axes) + "\n")


def audio_figure():
    record = json.loads((CASE / "record.json").read_text())
    assert record["synthetic_audio"] and all(e["skill"] != "listen" for e in record["events"])
    sound = WEB / "data/can-selective.m4a"
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(CASE / "episode.mp4"), "-map", "0:a:0"]
    subprocess.run(cmd + ["-c:a", "copy", "-movflags", "+faststart", str(sound)], check=True)
    raw = subprocess.check_output(["ffmpeg","-v","error","-i",str(sound),"-f","f32le","-c:a","pcm_f32le","-"])
    rate = 48000
    duration = record["endpoint"]["final_sim_s"] - record["start_sim_s"]
    count = round(duration * rate)
    samples = np.frombuffer(raw, dtype="<f4")
    assert count <= len(samples) <= count + 1024
    samples = samples[:count]
    start = record["start_sim_s"]
    with np.load(CASE / "sensors.npz") as sensors:
        forces = sensors["force_xyz_N"][...,2].sum(axis=2)
        touch_time = float(sensors["start_sim_s"]) + np.arange(len(forces))/float(sensors["touch_hz"])
    block = 240
    wave = samples[:len(samples)//block*block].reshape(-1,block)
    times = start + (np.arange(len(wave))+.5)*block/rate
    n_fft, hop = 1024, 240
    frames = np.lib.stride_tricks.sliding_window_view(samples, n_fft)[::hop]
    window = np.hanning(n_fft)
    amplitude = abs(np.fft.rfft(frames*window)) * (2/window.sum())
    amplitude[:,0] *= .5
    db = 20*np.log10(np.maximum(amplitude, 1e-7))
    bins = np.fft.rfftfreq(n_fft,1/rate)
    keep = bins <= 8000
    middle_times = start + (np.arange(len(frames))*hop+n_fft/2)/rate
    fig,axes = plt.subplots(3,1,figsize=(7.05,3.5),sharex=True,layout="constrained")
    axes[0].fill_between(times,wave.min(1),wave.max(1),color=BLUE,linewidth=.4)
    axes[0].set_ylabel("Audio (FS)")
    mesh=axes[1].pcolormesh(middle_times,bins[keep]/1000,db[:,keep].T,cmap="inferno",
                             shading="nearest",vmin=-90,vmax=-30,rasterized=True)
    axes[1].set_ylabel("Freq. (kHz)")
    colorbar=fig.colorbar(mesh,ax=axes[1],location="right",pad=.01,ticks=[-90,-60,-30])
    colorbar.set_label("dBFS",size=7)
    for side,name,ink,line in [(0,"Left",GREEN,"-"),(1,"Right",BLUE,"--")]:
        axes[2].plot(touch_time,forces[:,side],label=name,color=ink,ls=line,lw=1)
    axes[2].legend(frameon=False,ncol=2,loc="upper left",fontsize=7)
    axes[2].set(ylabel="Pad load (N)",xlabel="Simulation time (s)",xlim=(start,start+duration))
    axes[0].set_title("Thin-can transfer · selective sensing",loc="left",fontweight="bold",fontsize=10)
    peak = start + record["peak_bilateral_media_s"]
    for ax in [axes[0],axes[2]]:
        ax.axvline(peak,color=INK,ls=":",lw=.8)
    axes[1].axvline(peak,color="#f1dfb5",ls=":",lw=.8)
    publish_figure(fig,"sound-contact")
    write_playback_axes(start, start + duration)
    plt.close(fig)

def attached_audio():
    with ZipFile(DATA / "agents/can_transfer/evidence.zip") as archive:
        name="2026130400-A"
        turn=json.loads(archive.read(name+"/turns.jsonl").splitlines()[5])
        [(path,digest)] = [(p,h) for p,h in zip(turn["image_files"],turn["image_sha256"],strict=True)
                           if p.endswith("-audio.png")]
        image = archive.read(name+"/"+path)
    assert hashlib.sha256(image).hexdigest() == digest
    (WEB / "data/can-full-call6-audio.png").write_bytes(image)

def memory_figure():
    modes = ["replay","last_seen","latest"]
    totals = {(arm,m):0 for arm in "AC" for m in modes}
    with (DATA / "four-pair-memory-replay.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            totals[row["case"][-1],row["retention"]]+=int(row["attachments"])
    fig,axes=plt.subplots(1,2,figsize=(7.05,2.1),layout="constrained")
    for i,(arm,ax) in enumerate(zip("AC",axes)):
        values=[totals[arm,m] for m in modes]
        y=np.arange(3)
        ax.barh(y,values,.47,color=[PALE,GREEN,BLUE])
        ax.set_yticks(y,["All previous","Latest per channel","No previous"] if not i else [""]*3)
        ax.set_ylim(2.55,-.55)
        ax.set_title(["A · All sensors","C · Selective sensing"][i],loc="left",fontweight="bold")
        ax.set_xlabel("Image attachments");ax.set_xlim(0,1260 if not i else 135)
        for j,v in enumerate(values):
            ax.annotate(f"{v:,}",(v,j),xytext=(4,0),textcoords="offset points",va="center")
        ax.spines["left"].set_visible(False);ax.tick_params(axis="y",length=0)
    publish_figure(fig,"history-payload")
    plt.close(fig)

if __name__ == "__main__":
    audio_figure()
    attached_audio()
    memory_figure()
