"""Publish verified screenshots of the original PXSR-GEN3 for the commissioning trace.

Run on the commissioned Mac with the original application open on the thumb
proximal slot (the left jaw). The 1440 x 900 native desktop is read via XWD.
The visible numeric readouts, the transmitted frame, and the simulation time
must agree before a screenshot is accepted. No vendor software is redistributed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
BASE = 'http://127.0.0.1:18766'
GUEST = ['orbctl', 'run', '-m', 'so101-pxsr-sandbox', '-u', 'root', '-w', '/root',
         'chroot', '/srv/pxsr-root', 'env', 'DISPLAY=:44']


def request(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    with urlopen(Request(BASE + path, data=body, headers={'Content-Type': 'application/json'}), timeout=5) as response:
        return json.load(response)


def native_screen(folder):
    xwd = folder / 'screen.xwd'
    guest_file='/tmp/pxsr-verified-capture.xwd'
    subprocess.run([*GUEST,'xwd','-root','-silent','-out',guest_file],check=True)
    with xwd.open('wb') as output:
        subprocess.run(['ssh','-T','-o','BatchMode=yes','viewer@so101-pxsr-sandbox@orb',
                        'cat','/srv/pxsr-root'+guest_file],stdout=output,check=True)
    png = folder / 'screen.png'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(xwd), '-frames:v', '1', str(png)], check=True)
    return Image.open(png).convert('RGB')


def read_axis(image, y, tight=False):
    roi = image.crop((968, y-18, 1070, y+17))
    if tight:
        mask = roi.getchannel("B").point(lambda v: 0 if v>60 else 255)
        ink = ImageOps.invert(mask).getbbox()
        if not ink:
            return None
        mask=mask.crop(ink)
    else:
        mask = Image.new('L', roi.size)
        mask.putdata([0 if g > 70 and b > 100 and r < g*.55 else 255 for r,g,b in roi.get_flattened_data()])
    mask = ImageOps.expand(mask.resize((mask.width*4, mask.height*4)),20,fill=255)
    buf = io.BytesIO()
    mask.save(buf, format='PNG')
    result = subprocess.run(['tesseract','stdin','stdout','--psm','7','-c','tessedit_char_whitelist=-.0123456789'],
                            input=buf.getvalue(), capture_output=True, check=True)
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def selected_side(image, side):
    # Bottom edge of the selected thumb/index tab on the pinned v1.0.7 desktop.
    highlight = [image.getpixel((x,274))[0] for x in (980,1068)]
    return highlight[side] >= 25 and highlight[1-side] <= 5


def capture(folder, output, frames, trial, side=0):
    records = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i, frame in enumerate(frames):
            request('/api/frame', {'index':i,'trial':trial})
            expected = [round(sum(p[axis] for p in frame['taxels_xyz_N'][side])*10)/10 for axis in range(3)]
            deadline = time.monotonic()+100
            received_at = None
            while time.monotonic() < deadline:
                time.sleep(.35)
                board = request('/api/status')['vendor']['virtual_board'] or {}
                if not board.get('streaming') or (board.get('source_mode'),board.get('sequence')) != ('replay',i):
                    continue
                sent = board['auto_frames_sent']
                if received_at is None:
                    received_at = sent
                if sent <= received_at:
                    continue
                existing=output/f'{i:03d}.webp'
                try:
                    image = Image.open(existing).convert('RGB') if existing.is_file() else native_screen(folder)
                except (OSError,subprocess.CalledProcessError):
                    continue
                xyz = list(pool.map(lambda y: read_axis(image,y), [364,548,731]))
                if xyz != expected or not selected_side(image,side):
                    if existing.is_file():
                        image=native_screen(folder)
                        xyz=list(pool.map(lambda y: read_axis(image,y), [364,548,731]))
                    if xyz!=expected:
                        xyz=list(pool.map(lambda y:read_axis(image,y,True),[364,548,731]))
                    if xyz!=expected or not selected_side(image,side): continue
                reference = request('/api/reference') or {}
                if not (reference.get('source_match') and reference['mode']=='replay' and reference['sequence']==i
                        and reference.get('episode','check')==trial and reference['totals_N'][side]==xyz):
                    continue
                file = f'{i:03d}.webp'
                image.save(output / file, format='WEBP', lossless=True)
                records.append({'index':i,'t':frame['t'],'image':(output/file).relative_to(ROOT/'docs').as_posix(),
                                'display_xyz_N':xyz,'frame_sha256':reference['frame_sha256'],
                                'forces_N':reference['forces_N'],'totals_N':reference['totals_N']})
                print(i,frame['t'],xyz,flush=True)
                break
            else:
                raise RuntimeError(f'No verified original display for frame {i}.')
    return records


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trial', choices=['check','deep'], default='check')
    parser.add_argument('--side', choices=['left','right'], default='left',
                        help='Select the matching thumb/index proximal slot in the original app first.')
    args=parser.parse_args()
    media=ROOT/'docs/media'
    output=media/('pxsr-replay' if args.trial=='check' else 'grasp/pxsr')
    if args.side == 'right':
        output=output/'right'
    output.mkdir(parents=True,exist_ok=True)
    trace=json.loads((media/('trace.json' if args.trial=='check' else 'grasp/trace.json')).read_text())
    try:
        with tempfile.TemporaryDirectory() as temp:
            frames=capture(Path(temp),output,trace['frames'],args.trial, int(args.side=='right'))
        manifest={'source':f'Original PXSR-GEN3 v1.0.7 on a simulation-only HAND port; visible {args.side} pad aggregate in N. Native reception time is independent of simulation time.',
                  'sensor':'PX6AX-GEN3-CP-M3025-Core','slot':0 if args.side=='left' else 4,'frames':frames}
        (output/'index.json').write_text(json.dumps(manifest,separators=(',',':'),allow_nan=False)+'\n')
    finally:
        request('/api/frame',{'index':7,'trial':args.trial})
