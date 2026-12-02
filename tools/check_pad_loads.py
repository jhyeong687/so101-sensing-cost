"""Load each simulated pad with a gravity-driven spherical probe on a vertical guide."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from paxini_payload import decode_pad
from paxini_virtual_board import force_blocks
from sensors import POINTS_M, read_taxels

SIDES = ("left", "right")
GRAVITY = 9.80665


def vector(values):
    return " ".join(format(float(value), ".14g") for value in values)


def fixture():
    """Mount the original mesh and sensor frame face up without changing their alignment."""
    robot_xml = ET.parse(ROOT / "environment/so101.xml")
    robot = mj.MjModel.from_xml_path(str(ROOT / "environment/preview_scene.xml"))
    xml = ET.Element("mujoco")
    ET.SubElement(xml, "compiler", meshdir=str(ROOT / "environment/meshes"))
    xml.append(deepcopy(robot_xml.find("option")))
    assets = ET.SubElement(xml, "asset")
    world = ET.SubElement(xml, "worldbody")
    for idx, side in enumerate(SIDES):
        skin = side + "_skin"
        site = robot.site(side + "_sensor_frame")
        rotation = np.empty(9)
        mj.mju_quat2Mat(rotation, site.quat)
        offset = np.array([idx * .10, 0, 0]) - rotation.reshape(3, 3).T @ site.pos
        body = ET.SubElement(world, "body", pos=vector(offset), quat=vector(site.quat * [1, -1, -1, -1]))
        body.append(deepcopy(robot_xml.find(f".//site[@name='{site.name}']")))
        geom = deepcopy(robot_xml.find(f".//geom[@name='{skin}']"))
        geom.attrib.pop("material")
        body.append(geom)
        assets.append(deepcopy(robot_xml.find(f".//mesh[@name='{skin}']")))
    probe = ET.SubElement(world, "body", name="probe", pos="0 0 .012")
    ET.SubElement(probe, "joint", name="guide", type="slide", axis="0 0 1")
    ET.SubElement(probe, "geom", name="ball", type="sphere", size=".0015",
                  mass="1", contype="2", conaffinity="4", friction=".65 .003 .0002")
    return xml


def measure(template, side, xy, load):
    xml = deepcopy(template)
    index = SIDES.index(side)
    probe = xml.find(".//body[@name='probe']")
    probe.set("pos", vector([index * .10 + xy[0] / 1000, xy[1] / 1000, .012]))
    probe.find("geom").set("mass", str(load / GRAVITY))
    model = mj.MjModel.from_xml_string(ET.tostring(xml, encoding="unicode"))
    data = mj.MjData(model)
    mj.mj_forward(model, data)
    assert not np.any(read_taxels(model, data))
    for _ in range(round(.40 / model.opt.timestep)):
        mj.mj_step(model, data)
    mj.mj_forward(model, data)
    assert abs(data.qvel[0]) < 1e-6 and data.ncon == 1
    values = read_taxels(model, data)
    assert not np.any(values[1-index])
    force = values[index, :, 2]
    site = data.site(side + "_sensor_frame")
    contact_xy = (site.xmat.reshape(3, 3).T @ (data.contact[0].pos-site.xpos))[:2] * 1000
    weights = force / force.sum()
    center = weights @ POINTS_M[:, :2] * 1000
    _, payload = force_blocks(values)[index]
    board = np.array(decode_pad(payload))
    return {
        "pad": side, "probe_axis_xy_mm": xy, "weight_N": load,
        "solver_contact_xy_mm": contact_xy.tolist(), "pressure_centroid_xy_mm": center.tolist(),
        "centroid_error_mm": float(np.linalg.norm(center-contact_xy)),
        "continuous_sum_Fz_N": float(force.sum()), "force_error_N": float(abs(force.sum()-load)),
        "point_ids": (np.flatnonzero(force>0)+1).tolist(),
        "wire_nonzero_normal_ids": (np.flatnonzero(board[:, 2]>0)+1).tolist(),
        "wire_distributed_sum_Fz_N": float(board[:, 2].sum()),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    xml = fixture()
    rows = [measure(xml, side, [x, y], load)
            for side in SIDES for y in (4., 14.4, 24.8) for x in (-7., 0., 7.)
            for load in (.03, .30, 1.)]
    error = max(r["force_error_N"] for r in rows)
    center_error = max(r["centroid_error_mm"] for r in rows)
    assert error < .0001
    report = dict(scope="MuJoCo-only mechanical control; independently reset at each load and location",
                  guide="1.5 mm radius sphere, gravity on normal-only slide, 0.4 s settling",
                  wire="synthetic board distributed-force field, 0.1 N per count; independent of aggregate channel",
                  mujoco=mj.__version__, max_force_error_N=error, max_centroid_error_mm=center_error, trials=rows)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    for load in (.03, .30, 1.):
        group = [r for r in rows if r["weight_N"]==load]
        print(load, "N", len(group), "fields with a wire count:", sum(bool(r["wire_nonzero_normal_ids"]) for r in group))
    print("Worst force error (N), centroid offset (mm):", error, center_error)


if __name__ == "__main__":
    main()
