"""Draw the A/C decision loop and extract the thin-can frames sent to Astra."""
import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle
from PIL import Image


PAPER = Path(__file__).resolve().parent
DOCS = PAPER.parent / "docs"
CASE = "2026130400-C"
INK = "#142720"
MUTED = "#395249"
EDGE = "#9baca3"
BLUE = "#eaf2f8"
GREEN = "#edf4e5"
PURPLE = "#f0eaf6"
GOLD = "#876224"


def archived_samples():
    packet = json.loads((DOCS / f"media/astra-inputs/{CASE}.json").read_text())
    replay = json.loads((DOCS / f"media/astra/study/can_transfer/{CASE}/record.json").read_text())
    web = DOCS / "research" / "figures"
    for call, channel, skill, origin, label, note in (
        (10, "rgb_left", "sense_heat", "latest", "New left RGB", "Request thermal"),
        (11, "thermal", "move", "latest", "New thermal frame", "Lift the grasped can"),
        (21, "rgb_left", "finish", "history", "Retained left RGB", "Grade: success"),
    ):
        event = replay["events"][call - 1]
        entry = packet["calls"][call - 1]
        sample, digest, stamp, source = next(image for image in entry["images"] if image[0] == channel)
        if (event["call"], event["skill"], source) != (call, skill, origin):
            raise ValueError(f"Unexpected decision or sample at call {call}")
        pixels = base64.b64decode(packet["images"][digest])
        if hashlib.sha256(pixels).hexdigest() != digest:
            raise ValueError(f"Attachment digest mismatch for {sample} at call {call}")
        (web / f"pipeline-can-call-{call}.png").write_bytes(pixels)
        yield call, stamp, skill, label, note, Image.open(BytesIO(pixels))


def draw_pipeline():
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    fig = plt.figure(figsize=(7.13, 2.72), facecolor="white")
    ax = fig.add_axes([0, 0, 1, 1], xlim=(0, 713), ylim=(0, 272))
    ax.axis("off")

    def label(x, y, content, size=8, color=INK, weight="normal", family=None, align="left"):
        ax.text(x, y, content, size=size, color=color, weight=weight, family=family,
                ha=align, va="center")

    def box(x, y, width, height, fill):
        ax.add_patch(Rectangle((x, y), width, height, lw=.65, ec=EDGE, fc=fill))

    def arrow(start, end, color=MUTED, line="-"):
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=8,
                                     lw=.80, linestyle=line, color=color, shrinkA=0, shrinkB=0))

    label(6, 261, "(a) Sensor Skillbook decision loop", 10.1, weight="bold")
    scene = fig.add_axes([6/713, 122/272, 154/713, 124/272])
    scene.axis("off")
    scene.imshow(Image.open(DOCS / "research/figures/pipeline-scene.jpg"))
    label(83, 113, "Task setup (illustration)", 7.8, MUTED, align="center")
    for x, width, fill, heading, first, second in (
        (179, 116, BLUE, "Build request", "Goal and state", "Input and history"),
        (313, 116, PURPLE, "Astra", "Select one skill", "Simulation waits"),
        (447, 116, GREEN, "MuJoCo", "Observe, move,", "change grip, or end"),
        (581, 126, BLUE, "Return result", "State and samples", "or an error"),
    ):
        box(x, 196, width, 50, fill)
        label(x+8, 234, heading, 8.4, weight="bold")
        label(x+8, 218, first, 7.8)
        label(x+8, 207, second, 7.7, MUTED)
    for a, b in ((296, 312), (430, 446), (564, 580)):
        arrow((a, 221), (b, 221))
    ax.plot([644, 644, 236, 236], [195, 181, 181, 188], lw=.8, color=MUTED)
    arrow((236, 188), (236, 195))
    ax.text(440, 181, "Repeat until termination", size=7.7, ha="center", va="center",
            color=MUTED, bbox={"fc": "white", "ec": "none", "pad": 2})

    box(179, 104, 528, 65, "#f3f6f4")
    label(188, 152, "A  Full", 8.3, weight="bold")
    label(284, 152, "Latest bundle of all 8 channels", 8.2)
    label(188, 134, "C  Selective", 8.3, weight="bold")
    label(284, 134, "A sensing skill requests new sensor evidence", 8.2)
    label(188, 116, "Shared skills", 8.3, weight="bold")
    label(284, 116, "7 observations, 2 manipulation skills, 2 termination skills", 8.2)

    label(6, 91, "(b) Three archived decisions from the selective thin-can transfer", 9.0, weight="bold")
    for x, (call, stamp, skill, sensor, note, image) in zip((6, 245, 484), archived_samples(), strict=True):
        box(x, 5, 223, 73, "#f6f8f7")
        slot = fig.add_axes([(x+5)/713, 14/272, 92/713, 54/272], facecolor="#e5eae7")
        slot.set_xticks([])
        slot.set_yticks([])
        for spine in slot.spines.values():
            spine.set_visible(False)
        slot.imshow(image, interpolation="nearest")
        label(x+105, 65, f"Call {call}", 7.9, weight="bold")
        label(x+105, 52, sensor, 7.3)
        label(x+105, 41, f"Sample at {stamp:.2f} s", 7.2, MUTED)
        label(x+105, 27, skill, 7.8, GOLD, "bold", "monospace")
        label(x+105, 15, note, 7.05, MUTED)
    for a, b, line in ((231, 243, "-"), (470, 482, "--")):
        arrow((a, 41), (b, 41), line=line)
    fig.savefig(PAPER / "figures" / "decision-pipeline.pdf", metadata={"CreationDate": None})
    plt.close(fig)


if __name__ == "__main__":
    draw_pipeline()
