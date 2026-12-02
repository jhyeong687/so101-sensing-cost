"""Encode a seekable real-elapsed-time replay of a completed Astra ledger."""
from datetime import datetime
import json
import math
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw
from render_grasp_films import text


def timeline(turns):
    stamped = all(r.get("submitted_utc") and r.get("finished_utc") for r in turns)
    origin = datetime.fromisoformat(turns[0]["submitted_utc"]) if stamped else None
    def offset(stamp):
        return (datetime.fromisoformat(stamp)-origin).total_seconds()
    end = 0.
    events = []
    for i, r in enumerate(turns):
        if stamped:
            start = offset(r["submitted_utc"])
            returned = offset(r["finished_utc"])
            next_start = offset(turns[i+1]["submitted_utc"]) if i+1<len(turns) else returned+r["local_s"]
            if start < end-1.e-5 or returned < start or next_start < returned:
                raise ValueError("Nonmonotonic UTC ledger")
        else:
            start=end
            returned=start+r["wall_s"]
            next_start=returned+r["local_s"]
        end=next_start
        events.append(dict(call=r["index"],start_s=start,returned_s=returned,end_s=end,
                           request_wall_s=r["wall_s"],local_s=r["local_s"],
                           submitted_utc=r.get("submitted_utc"),finished_utc=r.get("finished_utc"),
                           sim_before_s=r["simulation_before_s"],sim_after_s=r["simulation_after_s"]))
    return {"basis":"utc" if stamped else "sum_of_measured_intervals","duration_s":end,"events":events}


def encode(source, dest, record, clock):
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder=Path(tmp)
        subprocess.run(["ffmpeg","-v","error","-i",str(source),"-an","-fps_mode","passthrough",
                        "-threads","2","-q:v","2",str(folder/"frame-%06d.jpg")],check=True)
        frames=sorted(folder.glob("frame-*.jpg"))
        assert len(frames)==record["frames"]
        def at(t):
            idx=round((t-record["start_sim_s"])*record["fps"])
            return frames[max(0,min(len(frames)-1,idx))]
        durations=[]
        def add(path,t):
            if t<=0:return
            durations.append((path.name,t))
        for e in clock["events"]:
            start_frame=at(e["sim_before_s"])
            image=Image.open(start_frame).convert("RGB")
            draw=ImageDraw.Draw(image)
            draw.rectangle((0,486,732,547),fill="#101512")
            wait=e["returned_s"]-e["start_s"]
            mins,sec=divmod(wait,60)
            text(draw,20,501,f"Astra 응답 대기   #{e['call']}    {int(mins)}분 {sec:05.2f}초",23,"#bbea88")
            draw.rectangle((17,554,1129,605),fill="#101512")
            text(draw,20,559,"응답 대기 중 시뮬레이션 정지   ·   촉각 및 열화상 마지막 측정 유지",19,"#cad3cb")
            hold=folder/f"hold-{e['call']:03d}.jpg"
            image.save(hold,quality=94)
            # Short keyframe gaps make long still intervals seekable in browsers.
            count=max(1,math.ceil(wait/5))
            for _ in range(count):add(hold,wait/count)
            move=e["end_s"]-e["returned_s"]
            sim_delta=e["sim_after_s"]-e["sim_before_s"]
            n=max(1,math.ceil(min(sim_delta*record["fps"],move*50)))
            for j in range(n):
                fraction=(j+1)/n
                add(at(e["sim_before_s"]+sim_delta*fraction),move/n)
        listing=["ffconcat version 1.0"]
        # Quantize absolute timestamps so rounding drift cannot accumulate across calls.
        elapsed=0.
        for filename,duration in durations:
            previous=round(elapsed*1000)
            elapsed+=duration
            ms=round(elapsed*1000)-previous
            if ms:
                listing.extend([f"file '{filename}'","option framerate 1000",f"duration {ms/1000:.3f}"])
        listing.extend([f"file '{frames[-1].name}'","option framerate 1000"])
        assert abs(elapsed-clock["duration_s"])<1.e-4
        (folder/"timing.ffconcat").write_text("\n".join(listing)+"\n")
        subprocess.run(["ffmpeg","-v","error","-y","-safe","0","-f","concat","-i",str(folder/"timing.ffconcat"),
                        "-an","-fps_mode","vfr","-enc_time_base","1:1000","-c:v","libx264","-bf","0","-g","120",
                        "-threads","2","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-movflags","+faststart",
                        str(folder/"elapsed.mp4")],check=True)
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-of","json",
                                                   str(folder/"elapsed.mp4")],text=True))
        if abs(float(probe["format"]["duration"])-clock["duration_s"])>.05:
            raise ValueError(f"Elapsed video duration differs from ledger: {probe['format']['duration']}")
        (folder/"elapsed.mp4").replace(dest)
