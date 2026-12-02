"""Render the observer camera at native 1080p from the archived study commands."""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile

import mujoco
import numpy as np

from capture_lab_tasks import VIEWS
from episode_films import MEDIA, PRIMARY, VIEW, digest
from preview_rig import render_view
from replay_endpoint import check
from sensors import visual_options


class StudyCamera:
    def __init__(self, stack, record, stage, source):
        self.stack, self.record, self.stage = stack, record, stage
        self.source = source
        self.frames = 0

    def attach(self, bench):
        width, height, fps = 1920, 1080, self.record["fps"]
        bench.model.vis.global_.offwidth = width
        bench.model.vis.global_.offheight = height
        renderer = self.stack.enter_context(mujoco.Renderer(bench.model, width=width, height=height))
        opts = visual_options()
        target, eye, lens = VIEWS[VIEW[self.record["task"]]][0]
        eye = np.array(eye)
        start = bench.steps
        assert abs(start / bench.hz - self.record["start_sim_s"]) < 1e-6
        command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
                   "-i", str(self.source), "-map", "0:v", "-map", "1:a?", "-c:a", "copy",
                   "-c:v", "libx264", "-threads", "3", "-preset", "veryfast", "-crf", "16",
                   "-pix_fmt", "yuv420p", "-g", str(fps), "-movflags", "+faststart",
                   str(self.stage / "camera.mp4")]
        self.encoder = self.stack.enter_context(subprocess.Popen(command, stdin=subprocess.PIPE))
        self.stack.callback(self.encoder.stdin.close)
        peak_tick = round(self.record["peak_bilateral_media_s"] * bench.hz)
        def capture():
            tick = bench.steps - start
            on_frame = tick % (bench.hz // fps) == 0
            if on_frame or tick == peak_tick:
                image = render_view(renderer, bench.data, opts, eye, target, [0, 0, 1], lens)
                if on_frame:
                    self.encoder.stdin.write(image.tobytes())
                    self.frames += 1
                if tick == 0:
                    image.save(self.stage / "camera-start.webp", quality=94, method=5)
                if tick == peak_tick:
                    image.save(self.stage / "camera.webp", quality=94, method=5)
        advance = bench.advance
        def recorded(steps):
            for _ in range(steps):
                advance(1)
                capture()
        bench.advance = recorded
        capture()

    def decision(self, turn):
        pass  # replay_endpoint checks the simulation clock for every decision.


def render(folder):
    record = json.loads((folder / "record.json").read_text())
    case = PRIMARY / record["task"] / record["case"]
    for name, expected in record["source_sha256"].items():
        assert digest(case / name) == expected
    assert digest(folder / "episode.mp4") == record["media_sha256"]["episode.mp4"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        with ExitStack() as stack:
            movie = StudyCamera(stack, record, stage, folder / "episode.mp4")
            endpoint = check(case, movie)
        assert movie.encoder.returncode == 0 and movie.frames == record["frames"]
        assert endpoint == record["endpoint"]
        probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                         "-show_streams", "-of", "json", str(stage / "camera.mp4")])
        stream = json.loads(probe)["streams"][0]
        assert (stream["width"], stream["height"], int(stream["nb_frames"])) == (1920,1080,movie.frames)
        for name in ("camera.mp4", "camera.webp", "camera-start.webp"):
            (stage / name).replace(folder / name)
    print(record["case"], movie.frames, "frames", flush=True)


if __name__ == "__main__":
    for path in sorted((MEDIA / "study").glob("*/*/record.json")):
        render(path.parent)
