"""Render the two CP-M3025 pads from the independently decoded board recordings."""
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "docs/media"
VIEW = (720, 450)
MM_PER_NEWTON = 18
PLANAR_SCALE = 8.8
AZIMUTH, ELEVATION = map(math.radians, (36, -24))


def project(x, y, z):
    horizontal = math.cos(AZIMUTH) * x + math.sin(AZIMUTH) * z
    rotated_z = -math.sin(AZIMUTH) * x + math.cos(AZIMUTH) * z
    vertical = -(math.cos(ELEVATION) * y - math.sin(ELEVATION) * rotated_z)
    return horizontal, vertical


def outline(points):
    ordered = sorted(points)

    def half(span):
        edge = []
        for point in span:
            while len(edge) > 1:
                a, b = edge[-2:]
                turn = (b[0]-a[0])*(point[1]-a[1]) - (b[1]-a[1])*(point[0]-a[0])
                if turn > 0:
                    break
                edge.pop()
            edge.append(point)
        return edge[:-1]

    return half(ordered) + half(reversed(ordered))


def arrow(draw, start, end, color, width):
    x, y = start
    ex, ey = end
    length = math.hypot(ex-x, ey-y)
    if length < 0.5:
        return
    ux, uy = (ex-x)/length, (ey-y)/length
    head = min(13, length*0.46)
    draw.line((x,y,ex,ey), fill=color, width=width)
    draw.polygon((end, (ex-head*ux+head*.55*uy,ey-head*uy-head*.55*ux),
                       (ex-head*ux-head*.55*uy,ey-head*uy+head*.55*ux)), fill=color)


def draw_distribution(coordinates, forces, millimeters_per_newton=MM_PER_NEWTON, middle=None):
    image = Image.new("RGB", VIEW, "#101614")
    draw = ImageDraw.Draw(image)
    draw.line((360,30,360,414), fill="#35423a", width=2)
    for center_x, pad, color in zip((181,543), forces, ("#b9f479","#80dbec"), strict=True):
        points = [(center_x+PLANAR_SCALE*px, 192+PLANAR_SCALE*py)
                  for px,py in (project(x,y-14.19,z-4.4) for x,y,z in coordinates)]
        hull = outline(points)
        draw.polygon(hull, fill="#1b2620", outline="#506257", width=3)
        if middle is not None:
            band = outline([point for i,point in enumerate(points) if middle[i]])
            draw.polygon(band,fill="#2b3a31")
        for (x,y),(fx,fy,fz) in zip(points,pad,strict=True):
            active = any((fx,fy,fz))
            radius = 4 if active else 3
            draw.ellipse((x-radius,y-radius,x+radius,y+radius), fill=color if active else "#53665b")
        # Fz is positive for compression into the pad, opposite its geometric Z.
        for (x,y),(fx,fy,fz) in zip(points,pad,strict=True):
            dx,dy = project(fx,fy,-fz)
            scale = PLANAR_SCALE * millimeters_per_newton
            arrow(draw,(x,y),(x+scale*dx,y+scale*dy),color,5)
        # Mark the base separately from the tip so the contact point stays readable.
        for (x,y),force in zip(points,pad,strict=True):
            if any(force):
                draw.ellipse((x-5,y-5,x+5,y+5), fill="#101614",outline="#f1f8f3",width=2)
    return image


def main():
    for trace_file,replay_dir,scale in (("grasp/trace.json","grasp/pxsr",MM_PER_NEWTON),("trace.json","pxsr-replay",7)):
        trace=json.loads((MEDIA/trace_file).read_text())
        folder=MEDIA/replay_dir
        captures=json.loads((folder/"index.json").read_text())["frames"]
        output=folder/"vectors"
        output.mkdir(exist_ok=True)
        for snapshot,capture in zip(trace["frames"],captures,strict=True):
            assert snapshot["t"]==capture["t"]
            data = np.asarray(capture["forces_N"])
            assert data.shape == (2,77,3)
            raw = np.asarray(snapshot["taxels_xyz_N"])
            encoded = np.clip(np.rint(raw*10), [-128,-128,0], [127,127,255])/10
            # An axis or taxel swap must stop the export, even when the sums are equal.
            if not np.array_equal(data,encoded):
                raise ValueError(f"Unexpected taxel order or force values at {capture['t']:.2f} s in {replay_dir}")
            draw_distribution(trace["taxel_xyz_mm"],data,scale).save(output/Path(capture["image"]).name,lossless=True)


def compare_middle_band():
    trace_path = MEDIA/"grasp/trace.json"
    vial_path = MEDIA/"materials/water-vial/sensors.npz"
    trace = json.loads(trace_path.read_text())
    coordinates = np.asarray(trace["taxel_xyz_mm"])
    middle = (coordinates[:,1] >= 9) & (coordinates[:,1] < 20)
    time = 3.
    box = next(frame["taxels_xyz_N"] for frame in trace["frames"] if frame["t"] == time)
    with np.load(vial_path) as data:
        vial = data["taxels_xyz_N"][np.flatnonzero(data["tactile_t_s"] == time).item()]
    output = MEDIA/"contact-comparison"
    output.mkdir(exist_ok=True)
    summary = {}
    for name,values,source in (("box",box,trace_path),("vial",vial,vial_path)):
        forces = np.asarray(values,dtype=float)
        draw_distribution(coordinates,forces,middle=middle).save(output/f"{name}.webp",lossless=True)
        summary[name] = {
            "sample_t_s":time,
            "source":source.relative_to(MEDIA).as_posix(),
            "middle_band_pad_y_mm":[9,20],
            "middle_band_taxel_count":int(sum(middle)),
            "middle_band_left_right_Fz_N":forces[:,middle,2].sum(axis=1).round(6).tolist(),
            "total_left_right_Fz_N":forces[:,:,2].sum(axis=1).round(6).tolist(),
        }
    (output/"data.json").write_text(json.dumps(summary,indent=2)+"\n")


if __name__ == "__main__":
    main()
    compare_middle_band()
