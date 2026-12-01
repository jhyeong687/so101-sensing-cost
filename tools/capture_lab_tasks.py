"""Run example actions through the local skillbook and record the same MuJoCo states."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw

from preview_rig import ROOT, render_view
from render_grasp_films import text

sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import THERMAL_RAMP, THERMAL_SCALE, colorize
from lab_tasks import TASKS, THRESHOLD_C, THERMAL_ROI, WINDOW_S
from pilot import GOAL, EpisodeKey
from pilot_console import Bench
from sensors import read_taxels, visual_options
from skillbook import Skillbook
from task_panel_recording import TaskPanel

OUT = ROOT / "docs/media/lab-tasks"
VIDEO_HZ = 50
RECORD_HZ = 100
VIEWS = {
    "transport": [([.200,-.010,.040],[.50,-.28,.26],.255)],
    "dropper": [([.186,.042,.054],[.444,-.115,.143],.25),([.191,.047,.014],[.065,-.108,.045],.17)],
    "thermal_strip": [([.202,.013,.063],[.29,-.295,.163],.29),([.204,-.029,.031],[.125,-.16,.086],.29)],
}


def view_frame(renderer, data, options, task, phase, row, heat):
    image = Image.new("RGB", (1120,600), "#101614")
    for i, (target, eye, lens) in enumerate(VIEWS[task]):
        tile = render_view(renderer,data,options,np.array(eye),target,[0,0,1],lens)
        image.paste(tile,(i*560,56))
    draw = ImageDraw.Draw(image)
    text(draw,24,12,phase,28)
    text(draw,971,12,f"{row['sim_t_s']:05.2f} s",26,"#bbf275")
    draw.line((560,55,560,476),fill="#3d514a",width=2)
    text(draw,24,495,f"왼쪽 {row['pad_N'][0]:.2f} N   /   오른쪽 {row['pad_N'][1]:.2f} N",23,"#bbea88")
    if task == "dropper":
        outcome = "종이에 한 방울 도착" if row["landed"] else "낙하 중" if row["released"] else "분주 대기"
        detail = f"버튼 이동량 합계 {row['squeeze_mm']:.1f} mm"
        text(draw,24,538,"MuJoCo · 양쪽 손끝의 법선 하중",20,"#b7c4bc")
    else:
        value, at = row["observed_C"], row["thermal_t_s"]
        text(draw,24,538,"컵 표면 열화상 / 기준 34.0 °C",20,"#b7c4bc")
        outcome = "열화상 판독 대기" if value is None else f"{value:.2f} °C   ·   마지막 요청 {at:.2f} s"
        detail = f"시험지 담금 {row['immersion_s']:.2f} s"
        if heat is not None:
            x,y = 962,354
            image.paste(Image.fromarray(colorize(heat,THERMAL_SCALE,THERMAL_RAMP)).resize((144,108),Image.Resampling.NEAREST),(x,y))
            yy,xx = THERMAL_ROI
            draw.rectangle((x+xx.start*4.5,y+yy.start*4.5,x+xx.stop*4.5,y+yy.stop*4.5),outline="#f2ffda",width=2)
    text(draw,584,495,outcome,23,"#8cdbe6")
    text(draw,584,538,detail,20)
    return image


def run(task, profile, key, verify_only, panel_only=False):
    turns, rows = [], []
    phase = {"dropper":"스포이드 고정구","thermal_strip":"용액 온도 확인","transport":"따뜻한 통 찾기"}[task]
    observed, heat, heat_time, trigger = None,None,None,None
    with tempfile.TemporaryDirectory() as folder, ExitStack() as resources:
        is_transport=task=="transport"
        episode=EpisodeKey(2026120101,"labelled","close","fixture") if is_transport else EpisodeKey(20261201,"labelled","open","fixture")
        bench = Bench(episode,Path(folder),task=None if is_transport else task,thermal_profile=profile)
        target_body=bench.data.body(bench.mission.warm_body) if is_transport else None
        rest_z=float(target_body.xpos[2]) if is_transport else None
        resources.callback(bench.camera.close)
        book = Skillbook(bench,"C",None if is_transport else task)
        lab = bench.lab
        options = visual_options()
        poster = None
        panel = None
        if panel_only:
            panel = TaskPanel(resources,bench,OUT.parent/"materials"/key,VIEWS[task][0])
            panel.read_thermal()
        elif not verify_only:
            renderer = resources.enter_context(mj.Renderer(bench.model,width=560,height=420))
            command = ["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s","1120x600",
                       "-r",str(VIDEO_HZ),"-i","pipe:0","-an","-c:v","libx264","-preset","fast","-crf","17",
                       "-pix_fmt","yuv420p","-movflags","+faststart",str(OUT/(key+".mp4"))]
            encoder = resources.enter_context(subprocess.Popen(command,stdin=subprocess.PIPE))
            resources.callback(encoder.stdin.close)

        def sample(tick):
            nonlocal poster
            if tick%5: return
            t = tick/bench.hz
            pads = read_taxels(bench.model,bench.data)
            row = {"t":t, "sim_t_s":round(bench.data.time,4),"phase":phase,
                   "pad_N":pads[:,:,2].sum(axis=1).tolist()}
            if is_transport:
                row.update(lift_mm=1000*(float(target_body.xpos[2])-rest_z))
            elif task=="dropper":
                row.update(squeeze_mm=float(lab.travel_mm),released=lab.released is not None,landed=lab.landed is not None)
            else:
                row.update(observed_C=observed,thermal_t_s=heat_time,immersed=bool(lab.immersed),
                           immersion_s=round(lab.exposure_s,4),depth_mm=lab.depth_mm,
                           wetness=lab.wetness)
            rows.append(row)
            if panel:
                panel.sample(tick,pads)
            elif not verify_only and tick%10==0:
                frame = view_frame(renderer,bench.data,options,task,phase,row,heat)
                encoder.stdin.write(frame.tobytes())
                if task=="dropper" and row["landed"] and min(row["pad_N"])>1.5 and poster is None:
                    poster=frame
                elif task=="thermal_strip":
                    if profile=="below" or (row["wetness"]==1 and not lab.immersed and phase=="색 변화 확인"):
                        poster=frame

        advance = bench.advance
        clock_start = bench.steps
        def record(steps):
            for _ in range(steps):
                advance(1)
                if panel: panel.step()
                sample(bench.steps-clock_start)
        bench.advance = record
        sample(0)

        def call(skill, stage=None, **params):
            nonlocal phase, observed, heat_time, heat
            if stage: phase = stage
            req = {"skill":skill,**params}
            result = book.step(req)
            sensors = result.get("sensors",{})
            if skill=="sense_heat":
                observation = sensors["thermal"]
                observed = observation["cup_surface_roi_median_C"]
                heat_time = observation["t_s"]
                heat = bench.last_thermal.copy()
            turns.append(dict(request=req,t_s=bench.robot_state()["sim_t_s"],channels=list(sensors),
                              cup_readout_C=observed if skill=="sense_heat" else None))
            return result

        def move(stage, x, y, z, tilt):
            call("move",stage,xyz_m=[x,y,z],tilt_deg=tilt)

        if is_transport:
            call("look_left","고정 RGB 확인")
            x,y=target_body.xpos[:2].copy()
            move("따뜻한 통에 접근",x,y,.075,-16)
            move("용기 옆면으로 내리기",x,y,.008,-4)
            call("set_grip","양쪽 턱 닫기",gap_mm=21)
            move("따뜻한 통 들어 올리기",x,y,.051,-9)
            move("트레이로 운반",.200,-.071,.051,-9)
            move("트레이에 내려놓기",.200,-.071,.012,-4)
            call("set_grip","턱 열기",gap_mm=55)
            move("트레이에서 물러나기",.200,-.071,.064,-13)
            call("look_left","놓인 통 확인")
        elif task=="dropper":
            move("스포이드에 접근",.190,.046,.043,-6)
            call("set_grip","양쪽 버튼 누르기",gap_mm=22)
            pressure = call("feel_contact","손끝 하중 확인")["sensors"]
            assert min(sum(row[2] for row in pressure[side]["xyz_N"]) for side in ("touch_left","touch_right"))>.5
            call("set_grip","버튼 놓기",gap_mm=66)
            move("스포이드에서 물러나기",.190,.046,.080,-16)
            call("look_left","종이의 물방울 자국 확인")
        else:
            consecutive = 0
            while True:
                call("sense_heat")
                consecutive = consecutive+1 if observed>=THRESHOLD_C else 0
                if consecutive==2 or bench.data.time>=WINDOW_S-1e-8:break
            if consecutive==2:
                trigger = {"sim_t_s":heat_time,"temperature_C":observed}
                move("34 °C 도달 · 시험지에 접근",.190,.046,.025,-4)
                call("set_grip","시험지 손잡이 잡기",gap_mm=15)
                move("시험지 들어 올리기",.190,.046,.062,-11)
                move("검사 컵으로 이동",.204,-.029,.063,-13)
                move("종이 끝 담그기",.204,-.029,.021,-4)
                for _ in range(3): call("feel_contact","담그는 동안 손끝 확인")
                move("시험지 꺼내기",.204,-.029,.063,-13)
                move("컵 옆에서 시험지 보여주기",.190,.046,.063,-11)
                call("look_right","색 변화 확인")
            else:
                phase = "12초까지 기준 미달 · 시험지 건조 유지"
        result = call("finish")
        assert result["success"], result
        assert list(turns[-1]["channels"])==[]
        terminal_s = turns[-1]["t_s"]
        if is_transport:
            peak=max(row["lift_mm"] for row in rows)
            assert peak>35 and all(v<.05 for v in rows[-1]["pad_N"])
            checks={"peak_lift_mm":peak,"placed":True}
        elif task=="dropper":
            assert .02 < lab.landed-lab.released < .1 and lab.travel_mm < .1
            checks = dict(release_s=round(lab.released,4),paper_contact_s=round(lab.landed,4),
                          drop_volume_uL=4/3*np.pi*.002**3*1e9,peak_squeeze_mm=max(r["squeeze_mm"] for r in rows))
        elif profile=="warming":
            assert trigger and not lab.early_dip and lab.first_wet_s>trigger["sim_t_s"] and lab.exposure_s>=.5
            checks = dict(trigger=trigger, first_immersion_s=round(lab.first_wet_s,4),
                          immersion_s=round(lab.exposure_s,4),max_depth_mm=max(r["depth_mm"] for r in rows))
        else:
            assert trigger is None and lab.first_wet_s is None and terminal_s>=WINDOW_S
            assert all(turn["request"]["skill"] in ("sense_heat","finish") for turn in turns)
            checks = dict(highest_observed_C=max(turn["cup_readout_C"] for turn in turns[:-1]),immersion_s=0)
        # One second of the settled terminal state gives the viewer time to inspect it.
        record(bench.hz-(bench.steps-clock_start)%10)
        if panel:
            shift=panel.start_time
            if not is_transport:
                previous=json.loads((OUT/(key+".json")).read_text())
                assert previous["turns"]==turns and previous["result"]==result
                assert len(rows)==len(previous["rows"])
                np.testing.assert_array_equal([row["pad_N"] for row in rows],[row["pad_N"] for row in previous["rows"]])
            marks={}
            if task=="dropper":
                marks={"release":checks["release_s"]-shift,"landing":checks["paper_contact_s"]-shift}
            elif task=="thermal_strip":
                marks={"temperature_threshold_C":THRESHOLD_C}
                if trigger:
                    marks.update(trigger=trigger["sim_t_s"]-shift,immersion=checks["first_immersion_s"]-shift)
            panel.finish(rows,marks)
            if is_transport:
                (panel.folder/"decisions.json").write_text(json.dumps({"goal":GOAL,"turns":turns,"result":result,"audit":checks},indent=2,ensure_ascii=False)+"\n")
        elif not verify_only:
            assert poster is not None
            poster.save(OUT/(key+".webp"),quality=91)
    print(key, result["reason"], checks, "terminal", terminal_s, flush=True)
    if not verify_only and not panel_only:
        assert encoder.returncode==0
        payload = {"goal":TASKS[task][0],"start_s":.25,"duration_s":rows[-1]["t"],
                   "sample_hz":RECORD_HZ,"video_fps":VIDEO_HZ,"terminal_s":terminal_s,
                   "result":result,"audit":checks,"turns":turns,"rows":rows}
        (OUT/(key+".json")).write_text(json.dumps(payload,separators=(",",":"),ensure_ascii=False,allow_nan=False)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording",nargs="?",choices=("dropper","warming","below","transport"))
    output=parser.add_mutually_exclusive_group()
    output.add_argument("--verify-only",action="store_true")
    output.add_argument("--panel",action="store_true",help="Export the synchronized materials panel assets")
    args=parser.parse_args()
    if args.recording=="transport" and not args.panel:
        parser.error("transport is available with --panel")
    if not args.verify_only: OUT.mkdir(exist_ok=True)
    for task,profile,key in (("dropper","warming","dropper"),("thermal_strip","warming","warming"),("thermal_strip","below","below"),("transport","warming","transport")):
        if args.recording in (None,key) and (task!="transport" or args.panel):
            run(task,profile,key,args.verify_only,args.panel)
