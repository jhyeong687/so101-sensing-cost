"""Check camera timestamps, left/right mounting, contact locations and force reconstruction."""
import json
import subprocess
from pathlib import Path
import sys
import hashlib
import wave

import mujoco as mj
import numpy as np
from PIL import Image

from capture_grasp import ROOT, drive_grasp, grasp_poses
from sensors import POINTS_M
from check_paxini_alignment import hand_decoder, quantization_check

MEDIA = ROOT/"docs/media"
sys.path.insert(0,str(ROOT/"tools/vendor-viewer"))
from capture_gui_replay import selected_side


def verify(trial, decoder):
    base = MEDIA/("grasp/pxsr" if trial=="deep" else "pxsr-replay")
    stream = json.loads((MEDIA/"monitor"/(trial+".json")).read_text())
    readings = np.zeros((len(stream["rows"]),2,77,3))
    residual = 0.
    for i,(pads,contacts) in enumerate(zip(stream["rows"],stream["solver_contacts"],strict=True)):
        predicted = np.zeros((2,77,3))
        for side in range(2):
            ids = [v[0] for v in pads[side]]
            assert ids==sorted(set(ids)) and all(1<=n<=77 for n in ids)
            for n,*f in pads[side]:
                readings[i,side,n-1]=f
            for x,y,z,*force in contacts[side]:
                d2=np.sum((POINTS_M[:,:2]*1000-[x,y])**2,axis=1)
                ordered=np.argsort(d2)[:3]
                weights=1/(d2[ordered]+.65**2)
                predicted[side,ordered]+=np.outer(weights/sum(weights),force)
        residual=max(residual,float(np.max(abs(predicted-readings[i]))))
    assert residual<1e-12 and not readings[-1].any()
    ts=np.arange(len(readings))/stream["tactile_hz"]
    codec=quantization_check(readings,ts,decoder)
    receipts=[json.loads((d/"index.json").read_text()) for d in (base,base/"right")] if trial in ("deep","check") else []
    if receipts:assert [v["slot"] for v in receipts]==[0,4]
    proof=[]
    for l,r in zip(*(v["frames"] for v in receipts),strict=True):
        assert l["index"]==r["index"] and l["t"]==r["t"] and l["frame_sha256"]==r["frame_sha256"]
        raw=readings[round(l["t"]*100)]
        for side,record in enumerate((l,r)):
            np.testing.assert_array_equal(np.rint(10*raw)/10,record["forces_N"])
            np.testing.assert_array_equal(np.rint(10*raw[side].sum(axis=0))/10,record["display_xyz_N"])
            path=ROOT/"docs"/record["image"]
            with Image.open(path) as image:
                assert selected_side(image.convert("RGB"),side), path
            proof.append(hashlib.sha256(path.read_bytes()).hexdigest())
    mp4=MEDIA/"monitor"/(trial+".mp4")
    video=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0",
        "-show_entries","frame=best_effort_timestamp_time","-of","json",str(mp4)]))["frames"]
    times=[float(row["best_effort_timestamp_time"]) for row in video]
    assert len(times)==stream["audit"]["video_frames"] and times[-1]==ts[-1]
    np.testing.assert_allclose(times,np.arange(len(times))/50,rtol=0,atol=1e-8)
    output=dict(simulation_samples=len(readings),vectors=codec["vectors"],video_frames=len(times),
                checked_native_screens=len(proof),maximum_spatial_reconstruction_error_N=residual,
                source_sha256=hashlib.sha256((MEDIA/"monitor"/(trial+".json")).read_bytes()).hexdigest(),
                video_sha256=hashlib.sha256(mp4.read_bytes()).hexdigest(),vendor_decoder=codec["vendor_example"])
    if trial in ("vial","deep"):
        vial=trial=="vial"
        scene="vial_scene.xml" if vial else "preview_scene.xml"
        m=mj.MjModel.from_xml_path(str(ROOT/"environment"/scene))
        d=mj.MjData(m)
        poses=grasp_poses(m,d,.026,.032) if vial else grasp_poses(m,d)
        body=m.body("canister_1").id
        weight=-m.opt.gravity[2]*m.body_subtreemass[body]
        errors=[]
        for step in range(1,1601):
            drive_grasp(m,d,(step-1)/500,poses,19 if vial else 22);mj.mj_step(m,d);mj.mj_forward(m,d)
            if step==125:base_z=d.body("canister_1").xpos[2].item()
            if step%5 or step<1450:continue
            # At a stationary lift the vertical components on the pads oppose the sample's weight.
            rotations=np.array([d.site(s+"_sensor_frame").xmat.reshape(3,3) for s in ("left","right")])
            np.testing.assert_allclose(rotations[0].T @ rotations[1],stream["right_to_left"],atol=1e-12)
            local=readings[step//5].sum(axis=1)*[1,1,-1]
            support=-np.einsum("pij,pj->i",rotations,local)
            errors.append(abs(support[2]-weight))
            assert d.body("canister_1").xpos[2]-base_z>.029
        assert max(errors)/weight < .005
        output["static_hold"]=dict(time_s=[2.9,3.2],mass_kg=float(m.body_subtreemass[body]),
            weight_N=float(weight),max_abs_vertical_support_error_N=float(max(errors)),samples=len(errors))
    if trial in ("can","vial"):
        folder=MEDIA/"monitor"/(trial+"-sensors")
        low=json.loads((folder/"trace.json").read_text())
        with np.load(folder/"bench-raw.npz") as full:
            np.testing.assert_allclose(readings[1:],full["taxels_xyz_N"],atol=2e-7,rtol=0)
            np.testing.assert_allclose(ts[1:],full["tactile_t_s"],atol=1e-12,rtol=0)
            np.testing.assert_allclose([r["t"] for r in low["frames"]],full["frame_t_s"])
            np.testing.assert_allclose(full["thermal_subpage_t_s"][:,1],full["frame_t_s"])
            for key in ("thermal_C","rgb_left","rgb_right","wrist_rgb","depth_mm"):
                assert len(full[key])==len(low["frames"])==int(ts[-1]*4)
            for row in low["frames"]:
                np.testing.assert_allclose(row["taxels_xyz_N"],readings[round(row["t"]*100)],atol=2e-7,rtol=0)
        with wave.open(str(folder/"bench.wav")) as wav:
            assert wav.getframerate()==48000 and wav.getnframes()==int(48000*ts[-1]) and wav.getsampwidth()==3
            output["multimodal"]=dict(thermal_pairs=len(low["frames"]),audio_hz=48000,pcm_samples=wav.getnframes(),
                                      matched_tactile_samples=len(ts)-1)
    if trial=="vial":
        mask=(POINTS_M[:,1]>=.009)&(POINTS_M[:,1]<.020)
        central=readings[:,:,mask,2].sum(axis=2)
        np.testing.assert_allclose(central[300],stream["audit"]["at_3s_middle_Fz_N"])
        minima=central[285:321].min(axis=0)
        assert min(minima)>1
        raw=stream["solver_contacts"][300]
        assert all(any(9<=y<20 and fz>0 for x,y,z,fx,fy,fz in side) for side in raw)
        output["middle_band"]=dict(pad_y_mm=[9,20],hold_s=[2.85,3.20],
            min_Fz_N=minima.tolist(),at_3s_Fz_N=central[300].tolist(),lift_at_3s_mm=stream["audit"]["lift_at_3s_mm"])
    if trial=="can":
        assert ts[-1]==15 and len(readings)==1501 and len(video)==751
        bands=(POINTS_M[:,1]>=.009)&(POINTS_M[:,1]<.020)
        central=readings[550][:,bands,2].sum(axis=1)
        np.testing.assert_allclose(central,stream["audit"]["at_5_5s_middle_Fz_N"])
        shell=np.array(stream["shell"]["rows"])
        assert np.all(shell[:850,1]==0) and not readings[850].any()
        assert shell[-1,1]>.5 and shell[-1,1]==shell[:,1].max()
        events=stream["shell"]["yield_s"]
        assert all(9<t<11.5 for t in events) and len(events)>0
        audio=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0",
            "-show_entries","stream=start_time,duration,sample_rate","-of","json",str(mp4)]))["streams"][0]
        assert int(audio["sample_rate"])==48000 and float(audio["start_time"])==0 and abs(float(audio["duration"])-ts[-1])<.001
        output["can_shell"]=dict(yield_s=events,peak_indent_mm=shell[:,0].max(),final_residual_mm=shell[-1,1],
                                  lift_at_5_5s_mm=stream["audit"]["lift_at_5_5s_mm"],middle_Fz_at_5_5s_N=central.tolist())
    return output


if __name__=="__main__":
    decoder=hand_decoder(ROOT/"local/vendor-reference/Hand_UI.py")
    report={trial:verify(trial,decoder) for trial in ("can","vial","deep","check")}
    text=json.dumps(report,indent=2,allow_nan=False)+"\n"
    if "--save" in sys.argv:(MEDIA/"monitor/audit.json").write_text(text)
    print(text,end="")
