"""Commissioning controls for the vented shell surrogate and capped water vials."""
import hashlib
import json
from dataclasses import replace
from pathlib import Path
import sys
from unittest.mock import patch

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import smoothstep
from can_shell import CanShell, REST_SET_M, YIELD_M, COOL_TAU_S, CP_AL_J_PER_KG_K, HEAT_FRACTION
from kinematics import set_jaw_gap, solve_ik
from pilot import EpisodeKey, SPACING, VISIBILITY, cylinder_extent, cylinder_overlaps_rect, mission, reset, terminal_grade
from sensors import AudioMic, ThermalCamera, read_taxels


def optical_audit(sample):
    count = 0
    min_footprint, min_contrast = 768, 100.
    for i in range(3):
        for visibility in VISIBILITY:
            for spacing in SPACING:
                k = EpisodeKey(2026120101+i, visibility, spacing, sample)
                task = mission(k)
                m, d = reset(k)
                reverse = replace(task, warm_index=3-task.warm_index)
                with patch("pilot.mission", return_value=reverse):
                    twin, d2 = reset(k)
                assert np.array_equal(d.qpos,d2.qpos) and np.array_equal(m.geom_size,twin.geom_size)
                changed = set(np.flatnonzero(np.any(m.geom_rgba != twin.geom_rgba, axis=1)))
                allowed = {m.geom(f"patch_{s}").id for s in (1,2)} if visibility=="labelled" else set()
                assert changed == allowed
                camera = ThermalCamera(m, seed=7441, surface_overrides=task.surface_overrides)
                for parity in (0,1):
                    camera.capture_subpage(d,parity)
                ray_ids = camera.ids.reshape(24,4,32,4)
                medians = []
                for slot in (1,2):
                    root = m.body(f"canister_{slot}").id
                    mask = ((ray_ids >= 0) & (m.body_rootid[m.geom_bodyid[ray_ids]] == root)).mean(axis=(1,3)) >= .75
                    min_footprint = min(min_footprint, int(mask.sum()))
                    assert mask.sum() >= 2
                    medians.append(float(np.median(camera.frame[mask])))
                contrast = medians[task.warm_index-1]-medians[2-task.warm_index]
                assert contrast > 5.
                min_contrast = min(min_contrast,contrast)
                count += 1
    return {"layouts":count, "min_pixels_at_least_75pct_covered":min_footprint,
            "min_warm_minus_ambient_median_C":round(min_contrast,2), "counterfactual_visual_leak_checks":"passed"}


def pinch(model,data,end_gap,thermal_surfaces,with_click=True):
    """Privileged fixed sensor checkout, independent of warm assignment."""
    xy = data.body("canister_1").xpos[:2].copy()
    hi = solve_ik(model,data,[*xy,.075],-15)
    low = solve_ik(model,data,[*xy,.022],-9)
    data.qpos[:5]=hi; data.ctrl[:5]=hi
    set_jaw_gap(model,data,65); data.qpos[5:7]=data.ctrl[5:7]
    mj.mj_forward(model,data)
    shell, mic = CanShell(model), AudioMic(model,seed=8741)
    audio, events = hashlib.sha256(), []
    peak = force = peak_rise = max_pixel_delta = 0.
    reported_pixel_changes = 0
    thermal, reference = (ThermalCamera(model, seed=601,surface_overrides=thermal_surfaces) for _ in range(2))
    for i in range(1750):
        t=i*model.opt.timestep
        a = smoothstep((t-.15)/.7)
        data.ctrl[:5]=(1-a)*hi + a*low
        j = smoothstep((t-1.05)/.8)-smoothstep((t-2.35)/.7)
        set_jaw_gap(model,data,65.-(65.-end_gap)*j)
        mj.mj_step(model,data); mj.mj_forward(model,data)
        clicks=shell.update(data)
        audio.update(mic.sample_step(data,clicks if with_click else ()).tobytes())
        if clicks:
            events.append(round(data.time,4))
        if len(shell.addresses):
            telemetry=shell.telemetry(data)
            peak=max(peak,telemetry["indent_mm"][0])
            peak_rise=max(peak_rise,max(telemetry["temperature_rise_mK"]))
            assert np.all(shell.stored_J >= 0) and np.all(shell.stored_J <= shell.deposited_J + 1e-15)
            assert np.allclose(shell.released_J * HEAT_FRACTION,shell.deposited_J,atol=1e-15)
            # Test the projected radiometric increment with the same receiver noise realization.
            step=i+1
            hz=1./model.opt.timestep
            page=int(np.floor(step*8/hz+.5))
            if page and step == int(np.floor(page*hz/8+.5)):
                parity=(page-1)%2
                thermal.capture_subpage(data,parity,shell.temperature_offsets())
                reference.capture_subpage(data,parity)
                delta=(thermal.ideal_apparent_C-reference.ideal_apparent_C)*1000
                assert np.min(delta)>=-1e-8
                max_pixel_delta=max(max_pixel_delta,float(delta.max()))
                measured=thermal.checker==parity
                reported_pixel_changes += int(np.count_nonzero(thermal.frame[measured]!=reference.frame[measured]))
        if i%5==0:
            force=max(force,float(np.maximum(read_taxels(model,data)[:,:,2],0.).sum(axis=1).max()))
    return {"gap_command_mm":end_gap,"peak_indentation_mm":round(peak,4),
            "peak_pad_normal_N_at_100Hz":round(force,4),"yield_ticks_s":events,
            "final_residual_mm":shell.telemetry(data)["residual_mm"],
            "latched_sector_count":shell.telemetry(data)["events"],"pcm_sha256":audio.hexdigest(),
            "peak_local_rise_mK":round(peak_rise,6),
            "last_local_rise_mK":np.round(shell.telemetry(data)["temperature_rise_mK"],6).tolist(),
            "plastic_heat_mJ":np.round(shell.telemetry(data)["plastic_heat_mJ"],6).tolist(),
            "elastic_release_mJ":np.round(shell.telemetry(data)["elastic_release_mJ"],6).tolist(),
            "peak_ideal_visible_pixel_rise_mK":round(max_pixel_delta,6),
            "changed_quantized_subpage_pixels_with_identical_noise":reported_pixel_changes}


def grade_checks(sample):
    key=EpisodeKey(2026120101,"thermal_only","open",sample)
    task=mission(key)
    for delivered in (1,2):
        m,d=reset(key)
        at=m.jnt_qposadr[m.body(f"canister_{delivered}").jntadr[0]]
        d.qpos[at:at+7] = [.205, -.076, .02337, 1., 0., 0., 0.]
        mj.mj_forward(m,d); mj.mj_step(m,d,nstep=180)
        assert terminal_grade(m,d,task)[0] == (task.warm_index == delivered)
        if sample == "can" and task.warm_index == delivered:
            for slot,reason in ((delivered,"target_deformed"),(3-delivered,"distractor_deformed")):
                q=m.joint(f"shell_slide_{slot}_04").qposadr[0]
                m.qpos_spring[q]=REST_SET_M
                assert terminal_grade(m,d,task)==(False,reason)
                m.qpos_spring[q]=0.
    inner=np.array([.037,.030]); r=.016; h=.027
    assert np.allclose(cylinder_extent(r,h,[0,0,1]),[r,r])
    assert np.allclose(cylinder_extent(r,h,[1,0,0]),[h,r])
    assert not cylinder_overlaps_rect(inner+[.012,.012],[0,0,1],r,h,inner)
    assert cylinder_overlaps_rect(inner+[.010,.010],[0,0,1],r,h,inner)


def main():
    report = {"kind":"MuJoCo commissioning control; no agent or hardware runs", "optics":{},
              "physics":{"shell_sectors":12,"stiffness_N_per_m":800,"damping_Ns_per_m":.8,
                         "nominal_slide_travel_mm":3.,"latch_threshold_mm":YIELD_M*1000,
                         "plastic_rest_shift_mm":REST_SET_M*1000,"vented_model":True,
                         "snap_mode_Hz":[1410,2670],"snap_decay_s":.018, "heat_fraction":HEAT_FRACTION,
                         "sector_mass_g":.55,"heat_capacity_J_per_kg_K":CP_AL_J_PER_KG_K,
                         "cooling_tau_s":COOL_TAU_S,
                         "hardware_calibrated":False}}
    for sample in ("can","vial"):
        report["optics"][sample]=optical_audit(sample)
        grade_checks(sample)
    for sample in ("can","vial"):
        key=EpisodeKey(2026120101,"thermal_only","open",sample)
        task=mission(key)
        runs={}
        for gap in ((26,22) if sample=="can" else (19,)):
            m,d=reset(key)
            measurement=pinch(m,d,gap,task.surface_overrides)
            reverse=replace(task,warm_index=3-task.warm_index)
            with patch("pilot.mission",return_value=reverse):
                twin,d2=reset(key)
            opposite=pinch(twin,d2,gap,reverse.surface_overrides)
            for key_name in ("pcm_sha256", "latched_sector_count", "yield_ticks_s",
                             "peak_indentation_mm", "plastic_heat_mJ", "elastic_release_mJ"):
                assert opposite[key_name] == measurement[key_name]
            runs[str(gap)]=measurement
        if sample=="can":
            assert runs["26"]["latched_sector_count"]==[0,0] and runs["26"]["peak_pad_normal_N_at_100Hz"]>.2
            assert runs["22"]["latched_sector_count"][0]>=1 and runs["22"]["final_residual_mm"][0]>.5
            assert runs["26"]["peak_local_rise_mK"] == 0.
            assert 0 < runs["22"]["last_local_rise_mK"][0] < runs["22"]["peak_local_rise_mK"] < 3.
            assert runs["22"]["peak_ideal_visible_pixel_rise_mK"] <= runs["22"]["peak_local_rise_mK"]
            mute=pinch(*reset(key),22,task.surface_overrides,with_click=False)
            assert mute["pcm_sha256"]!=runs["22"]["pcm_sha256"]
            assert mute["latched_sector_count"]==runs["22"]["latched_sector_count"]
            assert mute["plastic_heat_mJ"] == runs["22"]["plastic_heat_mJ"]
        report[sample]={"runs_by_gap_mm":runs,"warm_swap_pcm_identical":True,"terminal_checks":"passed"}
    path=ROOT/"docs/media/sample-physics.json"
    path.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
