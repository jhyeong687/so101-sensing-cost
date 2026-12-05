"""Archive verified closed-loop Astra episodes as portable, variable-speed study films."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw

from study_scope import active_plan
from episode_wallclock import encode as encode_wallclock, timeline
from observation_exposure import exposure
from replay_endpoint import check, replay_settings
from bench_capture import colorize, THERMAL_RAMP, THERMAL_SCALE, write_pcm24
from capture_lab_tasks import VIEWS
from preview_rig import ROOT, render_view
from render_force_vectors import draw_distribution
from render_grasp_films import text
from sensors import AUDIO_HZ, POINTS_M, read_taxels, visual_options
from thermal_rgb import ThermalRGB

FPS = 50
WIDTH, HEIGHT = 1152, 608
NAMES = {"warm_transfer": "단단한 통 이송", "can_transfer": "얇은 캔 이송",
         "thermal_window": "가열 시험지", "dropper": "스포이드 분주"}
VIEW = {"warm_transfer": "transport", "can_transfer": "transport",
        "thermal_window": "thermal_strip", "dropper": "dropper"}
MEDIA = ROOT / "docs/media/astra"
PRIMARY = ROOT / "runs/wait-study"
LEGACY = {"warm_transfer": "astra-pilot", "can_transfer": "astra-can-v1",
          "thermal_window": "astra-window-v1", "dropper": "astra-dropper-v1"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, record):
    tmp = path.with_suffix(".tmp")
    content = json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if path.exists() and path.read_text() == content:
        return
    tmp.write_text(content)
    tmp.replace(path)


class EpisodeFilm:
    def __init__(self, folder, stack, task, case):
        self.folder, self.stack, self.task = folder, stack, task
        self.case = case
        self.events, self.forces, self.heat, self.sound = [], [], [], []
        self.frames = 0
        self.peak = -1.

    def attach(self, bench):
        self.bench = bench
        self.start = bench.steps
        self.render = self.stack.enter_context(mj.Renderer(bench.model, width=704, height=396))
        self.aligned = self.stack.enter_context(ThermalRGB(bench.model))
        self.options = visual_options()
        self.action = "초기 관측"
        cmd = ["ffmpeg","-hide_banner","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24",
               "-s",f"{WIDTH}x{HEIGHT}","-r",str(FPS),"-i","pipe:0","-an","-c:v","libx264",
               "-threads","2","-preset","veryfast","-crf","19","-g",str(FPS),"-pix_fmt","yuv420p",
               str(self.folder / "silent.mp4")]
        self.encoder = self.stack.enter_context(subprocess.Popen(cmd, stdin=subprocess.PIPE))
        self.stack.callback(self.encoder.stdin.close)
        advance = bench.advance

        def recorded(steps):
            for _ in range(steps):
                advance(1)
                self.sound.append(bench.ring[(bench.steps-1) % len(bench.ring)].copy())
                self.sample()

        bench.advance = recorded
        self.sample()

    def decision(self, turn):
        skill = (turn.get("action") or {}).get("skill") or turn.get("failure") or "응답 오류"
        self.action = f"#{turn['index']}  {skill}"
        self.events.append(dict(call=turn["index"], skill=skill, action=turn.get("action"),
                                at_s=round(turn["simulation_before_s"],5), until_s=round(turn["simulation_after_s"],5),
                                wall_s=turn["wall_s"], error=turn["result"].get("error") or turn.get("failure"),
                                prompt_sha256=turn["prompt_sha256"]))

    def sample(self):
        b = self.bench
        tick = b.steps - self.start
        if not self.heat or b.thermal_t > self.aligned.times[-1] + 1e-7:
            self.aligned.capture(b.data, b.thermal_t)
            self.heat.append(b.last_thermal.copy())
        if tick % (b.hz // 100) == 0:
            self.forces.append(read_taxels(b.model,b.data))
        if tick % (b.hz // FPS):
            return
        forces = self.forces[-1]
        loads = forces.sum(axis=1)[:,2]
        image = Image.new("RGB",(WIDTH,HEIGHT),"#101512")
        draw = ImageDraw.Draw(image)
        text(draw,20,9,NAMES[self.task],28)
        condition = {"A":"전체 센서", "C":"단계별 선택", "E":"동작 직후 선택 관측"}.get(self.case[-1],self.case[-1])
        text(draw,250,15,f"{condition}   ·   {self.case}",19,"#b7c4b9")
        text(draw,925,14,f"MuJoCo   {b.data.time:05.2f} s",20,"#bbea88")
        target,eye,lens = VIEWS[VIEW[self.task]][0]
        rgb = render_view(self.render,b.data,self.options,np.array(eye),target,[0,0,1],lens)
        text(draw,20,57,"작업 카메라",18)
        image.paste(rgb,(20,90))
        for x,label in ((740,"열센서와 같은 시야"),(942,"열화상  18–38 °C")):
            text(draw,x,58,label,17)
        image.paste(self.aligned.frames[-1].resize((192,144),Image.Resampling.LANCZOS),(740,90))
        heat = Image.fromarray(colorize(self.heat[-1],THERMAL_SCALE,THERMAL_RAMP))
        image.paste(heat.resize((192,144),Image.Resampling.NEAREST),(942,90))
        text(draw,740,238,f"고정 광축   ·   4 Hz   ·   {self.aligned.times[-1]:.2f} s",16,"#aebbb2")
        field = draw_distribution(POINTS_M*1000,forces,24).resize((384,240),Image.Resampling.LANCZOS)
        image.paste(field,(746,279))
        text(draw,752,266,"왼쪽 패드",16,"#bbf275")
        text(draw,955,266,"오른쪽 패드",16,"#80dbec")
        text(draw,756,502,f"{loads[0]:.2f} N",20,"#bbf275")
        text(draw,959,502,f"{loads[1]:.2f} N",20,"#80dbec")
        text(draw,20,501,"Astra 행동",17,"#afbaaf")
        text(draw,134,498,self.action,23)
        draw.line((20,548,1134,548),fill="#3a4940")
        text(draw,20,558,"기록된 명령 재실행   ·   연구자 계측 시야   ·   합성 마이크",18,"#afbaaf")
        text(draw,750,558,"점별 힘 벡터   ·   24 mm/N",17,"#c2ddbc")
        self.encoder.stdin.write(image.tobytes())
        if min(loads) > self.peak:
            self.peak = min(loads)
            self.peak_time = tick / b.hz
            self.poster = image.copy()
        self.frames += 1

    def finish(self, endpoint, keep_audio=False):
        self.encoder.stdin.close()
        if self.encoder.wait():
            raise RuntimeError("Video encoding failed")
        cmd=["ffmpeg","-hide_banner","-loglevel","error","-y","-i",str(self.folder/"silent.mp4")]
        if self.sound:
            samples=np.concatenate(self.sound)
            write_pcm24(self.folder/"audio.wav",samples)
            cmd+=["-i",str(self.folder/"audio.wav"),"-c:a","aac","-b:a","128k"]
        cmd+=["-c:v","copy","-movflags","+faststart",str(self.folder/"episode.mp4")]
        subprocess.run(cmd, check=True)
        self.poster.save(self.folder/"poster.webp",quality=88)
        np.savez_compressed(self.folder/"sensors.npz",start_sim_s=self.start/self.bench.hz,
                            touch_hz=100,force_xyz_N=np.asarray(self.forces,dtype=np.float32),
                            thermal_t_s=self.aligned.times,thermal_C=np.asarray(self.heat,dtype=np.float32))
        expected_s=endpoint["final_sim_s"]-self.start/self.bench.hz
        assert abs(self.frames/FPS-expected_s) <= 1/FPS+1.e-7
        if self.sound:
            assert abs(samples.size/AUDIO_HZ-expected_s)<1.e-6
        probe=subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",
                                      str(self.folder/"episode.mp4")],text=True)
        streams=json.loads(probe)["streams"]
        video=next(s for s in streams if s["codec_type"]=="video")
        assert video["codec_name"]=="h264" and int(video["nb_frames"])==self.frames
        assert any(s["codec_type"]=="audio" for s in streams)==bool(self.sound)
        (self.folder / "silent.mp4").unlink()
        if not keep_audio:
            (self.folder / "audio.wav").unlink(missing_ok=True)
        return dict(endpoint=endpoint, fps=FPS,frames=self.frames,media_s=self.frames/FPS,
                    start_sim_s=self.start/self.bench.hz,peak_bilateral_media_s=self.peak_time,
                    synthetic_audio=bool(self.sound),events=self.events)


def annotate_requests(case, record):
    turns = [json.loads(line) for line in (case / "turns.jsonl").read_text().splitlines()]
    record["real_clock"] = timeline(turns)
    seen = set()
    for event, turn in zip(record["events"], turns, strict=True):
        packet = json.loads((case / f"prompt-{event['call']:03d}.json").read_text())
        event.update(exposure(packet, seen), usage=turn.get("usage"))


def export(case, cohort, media_root=None):
    motion_only = cohort in {"direct", "subscription-feedback"}
    outcome = json.loads((case / "result.json").read_text())
    task = replay_settings(case, outcome)["task"]
    dest = (media_root if media_root is not None else MEDIA/cohort) / task / case.name
    sources={name:digest(case/name) for name in ("result.json","turns.jsonl","attempts.jsonl")}
    if (dest/"record.json").exists():
        old=json.loads((dest/"record.json").read_text())
        if sources!=old["source_sha256"]:
            raise ValueError(f"Source changed after export: {case.name}")
        if old.get("film_version") == 2:
            if motion_only and not all((dest / name).is_file() and digest(dest / name) == checksum
                                  for name, checksum in old["media_sha256"].items()):
                raise ValueError(f"Review damaged media before exporting again: {dest}")
            return
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/"export"
        stage.mkdir()
        with ExitStack() as stack:
            movie=EpisodeFilm(stage,stack,task,case.name)
            report=check(case,movie)
            info=movie.finish(report, keep_audio=motion_only)
        annotate_requests(case, info)
        if not motion_only:
            encode_wallclock(stage/"episode.mp4",stage/"elapsed.mp4",info,info["real_clock"])
        with np.load(stage/"sensors.npz") as raw:
            xyz = raw["force_xyz_N"]
            rows = [[[[int(i+1),*np.round(pad[i].astype(float),6).tolist()] for i in
                      np.flatnonzero(np.any(pad!=0,axis=1))] for pad in pair] for pair in xyz]
            # Keep absolute load independent of the visual arrow magnification.
            strength = xyz[...,2].sum(axis=-1).min(axis=1)
            info["peak_bilateral_media_s"] = int(np.argmax(strength))/100
            info["peak_bilateral_N"] = float(strength.max())
            (stage/"forces.json").write_text(json.dumps(dict(hz=100,positions_mm=(POINTS_M*1000).tolist(),
                                                        rows=rows),separators=(",",":"),allow_nan=False))
        names = ["episode.mp4", "forces.json", "sensors.npz", "poster.webp"]
        if not motion_only:
            names.append("elapsed.mp4")
        elif info["synthetic_audio"]:
            names.append("audio.wav")
        outputs = {name: digest(stage / name) for name in names}
        write_json(stage/"record.json",dict(film_version=2,task=task,case=case.name,cohort=cohort,
                                            source_sha256=sources,media_sha256=outputs,**info))
        if dest.exists():
            for name in (*outputs, "record.json"):
                (stage/name).replace(dest/name)
        else:
            os.rename(stage,dest)
    print(cohort,task,case.name,report["recorded_outcome"],info["frames"],"frames",flush=True)


def export_registered(root, dest):
    manifest = json.loads((root / "manifest.json").read_text())
    cohorts = {"direct_responses": "direct", "chatgpt_subscription_codex_cli": "subscription-feedback"}
    cohort = cohorts.get(manifest.get("backend"))
    if cohort is None or not all("slot" in row for row in manifest["plan"]):
        raise ValueError("Expected a registered experiment with numbered slots")
    catalog = []
    for row in manifest["plan"]:
        case = root / row["task"] / f"{row['seed']}-{row['arm']}"
        if not (case / "result.json").is_file():
            continue
        export(case, cohort, dest)
        relative = Path(row["task"]) / case.name
        record = json.loads((dest / relative / "record.json").read_text())
        catalog.append(dict(slot=int(row["slot"]), task=row["task"], case=case.name,
                            path=relative.as_posix(), outcome=record["endpoint"]["recorded_outcome"],
                            duration_s=record["media_s"], elapsed_s=record["real_clock"]["duration_s"]))
    dest.mkdir(parents=True, exist_ok=True)
    write_json(dest / "index.json", {"assigned": len(manifest["plan"]), "films": catalog})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--watch",action="store_true")
    p.add_argument("--include-legacy",action="store_true")
    p.add_argument("--registered-run", type=Path, help="Export completed registered subscription or direct-API episodes")
    p.add_argument("--output", type=Path, help="Registered films directory (default: RUN/films)")
    args=p.parse_args()
    if args.registered_run:
        if args.watch or args.include_legacy:
            p.error("The registered exporter reads a snapshot of completed episodes")
        export_registered(args.registered_run, args.output or args.registered_run / "films")
        return
    if args.output:
        p.error("--output requires --registered-run")
    folders=[("study",PRIMARY/task) for task in NAMES]
    if args.include_legacy:
        folders += [("deadline-pilot",ROOT/"runs"/name) for name in LEGACY.values()]
    assigned = {folder/f"{row['seed']}-{row['condition']}" for _,folder in folders if folder.parent == PRIMARY
                for row in active_plan(folder, json.loads((folder/"manifest.json").read_text()))}
    while True:
        completed=0
        for cohort,folder in folders:
            for result in sorted(folder.glob("*-?/result.json")):
                if cohort == "study" and result.parent not in assigned:
                    continue
                export(result.parent,cohort)
                completed+=cohort=="study"
        items=[]
        for file in sorted(MEDIA.glob("*/*/*/record.json")):
            rec=json.loads(file.read_text())
            items.append(dict(path=file.parent.relative_to(MEDIA).as_posix(),task=rec["task"],case=rec["case"],
                              cohort=rec["cohort"],outcome=rec["endpoint"]["recorded_outcome"],seconds=rec["media_s"]))
        write_json(MEDIA/"index.json",items)
        if not args.watch or completed==len(assigned):
            return
        time.sleep(45)


if __name__=="__main__":
    main()
