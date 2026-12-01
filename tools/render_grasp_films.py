"""Render the two public study films from measured simulation frames and native GUI evidence."""
from bisect import bisect_right
from functools import lru_cache
import json
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps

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


@lru_cache(maxsize=50)
def photo(path):
    with Image.open(path) as im:
        return im.convert('RGB')


def field(canvas,path,box,crop=None):
    image=photo(path)
    if crop: image=image.crop(crop)
    size=(box[2]-box[0],box[3]-box[1])
    fitted=ImageOps.contain(image,size)
    left=box[0]+(size[0]-fitted.width)//2
    top=box[1]+(size[1]-fitted.height)//2
    canvas.paste(fitted,(left,top))
    return left,top,fitted.width/image.width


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


def encode(path,frames,poster_index):
    command=['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{W}x{H}',
             '-framerate',str(FPS),'-i','pipe:0','-an','-c:v','libx264','-preset','fast','-crf','18',
             '-pix_fmt','yuv420p','-movflags','+faststart',str(path)]
    proc=subprocess.Popen(command,stdin=subprocess.PIPE)
    try:
        for i,frame in enumerate(frames):
            if i==poster_index:
                name='film-poster.webp' if path.stem=='contact' else 'grip-poster.webp'
                frame.save(path.with_name(name),quality=91)
            proc.stdin.write(frame.tobytes())
    finally:
        proc.stdin.close()
        if proc.wait():raise RuntimeError(f'Movie encoding failed for {path}')


def grasp():
    work=MEDIA/'grasp'
    samples=json.loads((work/'force.json').read_text())
    native=json.loads((work/'pxsr/index.json').read_text())['frames']
    native_times=[f['t'] for f in native]
    times=[row['t'] for row in samples]
    for n in range(266):
        t=min(5.5,.25+n/FPS*.5)
        src_step=min(2740,max(20,round(t*500/20)*20))
        src_t=src_step/500
        row=samples[max(0,bisect_right(times,src_t)-1)]
        screen=native[max(0,bisect_right(native_times,t)-1)]
        if t<1.35:phase='패드를 벌린 채 통의 옆면까지 내려갑니다'
        elif t<2.15:phase='양쪽 패드가 통을 감싸고 힘이 증가합니다'
        elif t<3.25:phase='접촉을 유지하며 통을 들어 올립니다'
        elif t<4:phase='양쪽에 하중을 유지한 채 내려놓습니다'
        else:phase='턱을 열면 접촉력이 0으로 돌아옵니다'
        im,d=base('깊게 잡아 들어 올리기','SO-ARM101   /   손끝 근접 관측',f'PaXini  /  양쪽 패드의 점별 힘   ·   {screen["t"]:.2f} s',t)
        x,y,scale=field(im,ROOT/'runs/grasp-film'/f'{src_step:04d}.jpg',(32,139,714,568))
        for pix,color in zip(row['contact_px'],[LIME,CYAN]):
            if pix is None:continue
            px,py=x+scale*pix[0],y+scale*pix[1]
            d.ellipse((px-10,py-10,px+10,py+10),outline='#121613',width=4)
            d.ellipse((px-8,py-8,px+8,py+8),outline=color,width=3)
        capture=ROOT/'docs'/screen['image']
        field(im,capture.parent/'vectors'/capture.name,(730,139,1174,518))
        d.line((1182,148,1182,518),fill='#55605a')
        field(im,capture,(1194,139,1408,518),crop=(964,335,1428,885))
        text(d,734,526,'왼쪽 패드',20,LIME)
        text(d,899,526,'오른쪽 패드',20,CYAN)
        text(d,734,551,'점별 힘 화살표 · 18 mm/N',16,MUTED)
        text(d,1194,526,'PaXini 원본 합력',20,MUTED)
        d.line((32,581,W-32,581),fill='#55605a')
        text(d,34,594,phase,29)
        text(d,34,657,f"왼쪽  {row['normal_N'][0]:.2f} N",24,LIME)
        text(d,246,657,f"오른쪽  {row['normal_N'][1]:.2f} N",24,CYAN)
        height=(row['object_z_m']-samples[24]['object_z_m'])*1000
        text(d,34,714,f'물체 상승  {height:.1f} mm     ·     재생 속도 0.5×',19,MUTED)
        text(d,734,596,'양쪽 패드의 법선 압축력   /   0–3 N',20,MUTED)
        chart(d,(736,637,1404,721),samples,t)
        text(d,734,732,'MuJoCo 촉각 100 Hz     ·     보드 수신 및 원본 표시 4 Hz',17,MUTED)
        yield im


def material():
    trials=json.loads((MEDIA/'materials/index.json').read_text())['trials'][:2]
    for n in range(225):
        t=min(max(x['frames'][-1]['t'] for x in trials),n/FPS*.60)
        im,d=base('같은 캔, 다른 파지','약한 파지   /   목표 턱 간격 26 mm','강한 파지   /   목표 턱 간격 21 mm',t)
        for side,trial in enumerate(trials):
            frames=trial['frames'];rows=trial['series']
            f=frames[max(0,bisect_right([r['t'] for r in frames],t)-1)]
            s=rows[max(0,bisect_right([r['t'] for r in rows],t)-1)]
            x=32+side*700
            field(im,ROOT/'docs'/f['rgb'],(x,139,x+678,566))
            d.line((x,581,x+674,581),fill='#55605a')
            text(d,x,598,f"왼쪽 {s['pad_N'][0]:.2f} N    오른쪽 {s['pad_N'][1]:.2f} N",25,LIME)
            text(d,x,648,f"순간 변형 {s['dent_mm']:.2f} mm    잔류 변형 {s['residual_mm']:.2f} mm",23)
        text(d,32,724,'MuJoCo 접촉 및 캔 외피 모형   ·   두 시험의 시뮬레이션 시작 시각을 기준으로 비교   ·   재생 속도 0.6×',19,MUTED)
        yield im


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('film',choices=['grasp','materials'])
    if p.parse_args().film=='grasp':
        encode(MEDIA/'grasp/contact.mp4',grasp(),140)
    else:
        encode(MEDIA/'materials/grip-comparison.mp4',material(),127)
