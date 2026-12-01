"""Render the public study films from synchronized simulation images and force samples."""
from contextlib import ExitStack
from functools import lru_cache
import json
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
MEDIA=ROOT/'docs/media'
LIME='#b3ee66'
CYAN='#72c8d9'
INK='#f1f4f1'
MUTED='#a4aea9'
W,H=1440,780
FPS=25


@lru_cache(maxsize=10)
def font(size):
    for path in ['/System/Library/Fonts/AppleSDGothicNeo.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']:
        if Path(path).exists():
            return ImageFont.truetype(path,size)
    raise RuntimeError('Install a Korean font to render the films.')


def text(draw,x,y,s,size,color=INK):
    draw.text((x,y),s,font=font(size),fill=color,anchor='la')


def base(title,left,right,secs):
    im=Image.new('RGB',(W,H),'#101313')
    d=ImageDraw.Draw(im)
    text(d,32,17,title,42)
    text(d,1196,27,f't = {secs:05.2f} s',28,LIME)
    d.line((32,83,W-32,83),fill='#55605a')
    text(d,34,98,left,22)
    text(d,734,98,right,22)
    return im,d


def chart(d,box,series,t):
    x,y,xx,yy=box
    end=series[-1]['t']
    for n in range(3):
        h=y+(yy-y)*n/2
        d.line((x,h,xx,h),fill='#333d36')
    for side,color in enumerate((LIME,CYAN)):
        pts=[(x+(xx-x)*s['t']/end,yy-(yy-y)*min(3,s['normal_N'][side])/3) for s in series if s['t']<=t]
        if len(pts)>1:d.line(pts,fill=color,width=3)
    px=x+(xx-x)*t/end; d.line((px,y,px,yy),fill=INK,width=1)


def encode(path,frames,poster_index,fps=FPS,audio=None):
    sound=['-i',str(audio),'-c:a','aac','-b:a','128k'] if audio else ['-an']
    command=['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{W}x{H}',
             '-framerate',str(fps),'-i','pipe:0',*sound,'-c:v','libx264','-preset','fast','-crf','18',
             '-pix_fmt','yuv420p','-movflags','+faststart',str(path)]
    proc=subprocess.Popen(command,stdin=subprocess.PIPE)
    try:
        for i,frame in enumerate(frames):
            if i==poster_index:
                name={'contact':'film-poster.webp','vial-lift':'vial-poster.webp','can-grasp':'can-poster.webp','grip-comparison':'grip-poster.webp'}[path.stem]
                frame.save(path.with_name(name),quality=91)
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        if proc.wait():raise RuntimeError(f'Movie encoding failed for {path}')


def grasp(trial="deep"):
    from render_force_vectors import draw_distribution
    import numpy as np
    stream=json.loads((MEDIA/'monitor'/(trial+'.json')).read_text())
    points=np.asarray(stream['taxel_xyz_mm'])
    samples=[{'t':i/stream['tactile_hz'],'normal_N':[sum(row[3] for row in pad) for pad in pads]}
             for i,pads in enumerate(stream['rows'])]
    can=trial=='can'
    vial=trial=='vial'
    middle=(points[:,1]>=9)&(points[:,1]<20) if vial else None
    fps=stream['video_hz']
    cmd=['ffmpeg','-loglevel','error','-i',str(MEDIA/'monitor'/(trial+'.mp4')),'-vf','crop=480:360:0:0',
         '-pix_fmt','rgb24','-f','rawvideo','pipe:1']
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as decoder:
        for n in range(stream['audit']['video_frames']):
            t=n/fps
            pixels=decoder.stdout.read(480*360*3)
            camera=Image.frombytes('RGB',(480,360),pixels)
            row=stream['rows'][round(t*stream['tactile_hz'])]
            pads=np.zeros((2,77,3))
            for side,readings in enumerate(row):
                for point,*f in readings:
                    pads[side,point-1]=f
            normal=pads[:,:,2].sum(axis=1)
            im,d=base('얇은 금속 캔 · 파지와 변형' if can else '물 바이알을 잡아 들어 올리기' if vial else '깊게 잡아 들어 올리기','SO-ARM101   /   손끝 근접 관측','CP-M3025   /   양쪽 패드 · 같은 표면 방향',t)
            im.paste(camera.resize((640,480),Image.Resampling.LANCZOS),(46,134))
            field_image=draw_distribution(points,pads,14 if can or vial else 18,middle=middle).resize((660,412),Image.Resampling.LANCZOS)
            im.paste(field_image,(735,146))
            text(d,766,565,f'왼쪽   {normal[0]:.2f} N',25,LIME)
            text(d,1112,565,f'오른쪽   {normal[1]:.2f} N',25,CYAN)
            if can:
                dent,residual,_=stream['shell']['rows'][round(t*stream['tactile_hz'])]
                text(d,766,600,f'순간 변형 {dent:.2f} mm    잔류 변형 {residual:.2f} mm',18,MUTED)
            if vial:
                text(d,766,602,'음영 띠  ·  패드 중앙 9–20 mm',18,MUTED)
            d.line((32,627,W-32,627),fill='#55605a')
            text(d,34,648,'패드 법선 압축력   /   0–3 N',23)
            text(d,34,707,'영상 50 fps   ·   촉각 100 Hz',19,MUTED)
            chart(d,(508,645,1402,730),samples,t)
            yield im
        if decoder.stdout.read(1) or decoder.wait():
            raise RuntimeError('Unexpected decoded camera frame count')


def material():
    trials=json.loads((MEDIA/'materials/index.json').read_text())['trials'][:2]
    with ExitStack() as stack:
        decoders=[]
        for trial in trials:
            source=MEDIA/'materials'/trial['id']/'motion.mp4'
            decoders.append(stack.enter_context(subprocess.Popen(['ffmpeg','-loglevel','error','-i',str(source),
                '-f','rawvideo','-pix_fmt','rgb24','pipe:1'],stdout=subprocess.PIPE)))
        last=[None,None]
        for n in range(int(max(t['duration_s'] for t in trials)*50)+1):
            t=n/50
            im,d=base('같은 캔, 다른 파지','약한 파지   /   목표 턱 간격 26 mm','강한 파지   /   목표 턱 간격 21 mm',t)
            for side,trial in enumerate(trials):
                pixels=decoders[side].stdout.read(640*360*3)
                if pixels:last[side]=Image.frombytes('RGB',(640,360),pixels)
                s=trial['series'][min(2*n,len(trial['series'])-1)]
                x=32+side*700
                im.paste(last[side],(x+18,186))
                d.line((x,581,x+674,581),fill='#55605a')
                text(d,x,598,f"왼쪽 {s['pad_N'][0]:.2f} N    오른쪽 {s['pad_N'][1]:.2f} N",25,LIME)
                text(d,x,648,f"순간 변형 {s['dent_mm']:.2f} mm    잔류 변형 {s['residual_mm']:.2f} mm",23)
                if t>trial['duration_s']:text(d,x,155,'이 시험 종료',18,MUTED)
            text(d,32,724,'MuJoCo 접촉 및 캔 외피 모델   ·   시험 시작 시각 기준   ·   영상 50 fps',19,MUTED)
            yield im
        if any(p.wait() for p in decoders):raise RuntimeError('Material camera decoding failed')


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('film',choices=['grasp','can','vial','materials'])
    film=p.parse_args().film
    if film=='grasp':
        encode(MEDIA/'grasp/contact.mp4',grasp(),100,fps=50)
    elif film=='can':
        encode(MEDIA/'monitor/can-grasp.mp4',grasp('can'),275,fps=50,audio=MEDIA/'monitor/can-sensors/bench.wav')
    elif film=='vial':
        encode(MEDIA/'monitor/vial-lift.mp4',grasp('vial'),150,fps=50)
    else:
        encode(MEDIA/'materials/grip-comparison.mp4',material(),150,fps=50)
