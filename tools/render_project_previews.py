"""Build silent, real-time project-page clips from the archived MuJoCo replays."""
import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1] / "docs" / "sensing-feedback"
RUNS = ROOT / "executions"
OUT = ROOT / "overview"
# The left work camera in the composite produced by episode_films.py.
CAMERA = "crop=704:396:20:90"
PREVIEWS = [
    ("can_transfer", "2026156000-E", 4.0, 4.4),
    ("warm_transfer", "2026156200-E", 2.0, 4.0),
    ("thermal_window", "2026156102-E", 11.7, 4.0),
    ("dropper", "2026156300-E", 0.6, 3.8),
]
METHODS = [("A", "All sensors"), ("C", "Separate requests"), ("E", "After movement")]
ENCODE = ["-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19", "-movflags", "+faststart"]


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", *args], check=True)


def comparison(tmp):
    # The three files share the same first MuJoCo timestamp. Freeze each shorter
    # trajectory on its own last frame until the longest has finished.
    records = []
    for arm, label in METHODS:
        folder = RUNS / "thermal_window" / f"2026156102-{arm}"
        records.append(json.loads((folder / "record.json").read_text()))
        header = Image.new("RGB", (512, 40), "#17211e")
        draw = ImageDraw.Draw(header)
        font = ImageFont.load_default(size=21)
        draw.text((12, 6), arm, fill="#b6ed70", font=font)
        draw.text((46, 6), label, fill="#eff4ee", font=font)
        header.save(tmp / f"{arm}.png")
        ffmpeg("-i", str(folder / "episode.mp4"), "-i", str(tmp / f"{arm}.png"),
               "-filter_complex", f"[0:v]{CAMERA},scale=512:288,fps=25[v];[1:v][v]vstack=inputs=2",
               *ENCODE, str(tmp / f"{arm}.mp4"))
    assert len({r["start_sim_s"] for r in records}) == 1
    length = max(r["media_s"] for r in records)
    args = [v for arm, _ in METHODS for v in ("-i", str(tmp / f"{arm}.mp4"))]
    padded = "".join(f"[{i}:v]tpad=stop_mode=clone:stop_duration={length}[v{i}];" for i in range(3))
    for name, stack in [("wide", "hstack"), ("stacked", "vstack")]:
        dest = OUT / f"thermal-{name}.mp4"
        ffmpeg(*args, "-filter_complex", padded + f"[v0][v1][v2]{stack}=inputs=3",
               "-t", str(length), *ENCODE, str(dest))
        ffmpeg("-i", str(dest), "-frames:v", "1", str(dest.with_suffix(".jpg")))


def main():
    OUT.mkdir(exist_ok=True)
    for task, case, offset, duration in PREVIEWS:
        source = RUNS / task / case / "episode.mp4"
        dest = OUT / f"{task}.mp4"
        ffmpeg("-ss", str(offset), "-i", str(source), "-t", str(duration),
               "-vf", CAMERA + ",scale=576:324,fps=25", *ENCODE, str(dest))
        ffmpeg("-ss", str(duration / 2), "-i", str(dest), "-frames:v", "1", str(dest.with_suffix(".jpg")))
    with tempfile.TemporaryDirectory() as tmp:
        comparison(Path(tmp))


if __name__ == "__main__":
    main()
