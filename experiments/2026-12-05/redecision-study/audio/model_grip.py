"""Let Astra's grip decisions drive both physical continuations of each matched can."""
import argparse
import base64
import fcntl
import hashlib
import json
import random
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import run_redecision as sim

ROOT = sim.first.ROOT
sys.path.insert(0, str(sim.HERE.parent / "model-probe"))
sys.path.insert(0, str(ROOT / "tools"))
from probe import GOAL, SCHEMA, spectrogram
from run_astra_study import write_json
from subscription_probe import policy

RUN = ROOT / "runs/2026-12-05-astra-grip"
SEEDS = (2026193500, 2026193501)


def schedule():
    worlds = [(s,k) for s in SEEDS for k in sim.STIFFNESSES]
    random.Random(761923).shuffle(worlds)
    return [{"seed":s,"stiffness":k,"arms":(["fresh","stale"] if i%2==0 else ["stale","fresh"])}
            for i,(s,k) in enumerate(worlds)]


def execute(world, folder, agent):
    first_hash = None
    first_release = None
    first_images = []
    first_metadata = None
    branches = []
    for mode in world["arms"]:
        def decide(samples, start, now):
            nonlocal first_hash, first_release, first_images, first_metadata
            # Match the 24-bit microphone encoding used to commission these simulated sounds.
            pcm = (np.rint(np.clip(samples, -1, 1)*(2**23-1))/(2**23-1)).astype(np.float32)
            raw_hash = hashlib.sha256(pcm.tobytes()).hexdigest()
            early = now == sim.G1 * sim.DT
            if early and first_hash is not None:
                if first_hash != raw_hash:
                    raise ValueError("First observation differs between physical replays")
                return first_release
            step = folder / ("first" if early else mode)
            step.mkdir(exist_ok=True)
            wav = step / "microphone.wav"
            sim.first.write_pcm24(wav, pcm)
            if not np.array_equal(sim.first.donor_pcm(wav), pcm):
                raise ValueError("Archived WAV differs from the input to the spectrogram encoder")
            paths = []
            windows = []
            for i, block in enumerate(pcm.reshape(5, 12000)):
                png = base64.b64decode(spectrogram(block).split(",",1)[1], validate=True)
                image = step / f"mic-{i+1}.png"
                image.write_bytes(png)
                paths.append(image)
                windows.append([round(start+i*.25,2),round(start+(i+1)*.25,2)])
            record = {"decision_time_s": now,"microphone_windows_s_in_image_order": windows}
            message = {"current": record}
            images = paths
            if not early:
                message = {"previous": first_metadata, "previous_action":"hold", "current":record}
                images = first_images + paths
            prompt = json.dumps(message, separators=(",",":"))
            packet = {"model_input":message,"prompt_sha256":hashlib.sha256(prompt.encode()).hexdigest(),
                      "image_sha256":[hashlib.sha256(p.read_bytes()).hexdigest() for p in images],
                      "mic_pcm_sha256":raw_hash}
            attempt = step / "attempt.json"
            receipt = step / "response.json"
            if attempt.exists():
                saved = json.loads(attempt.read_bytes())
                if not receipt.is_file() or any(saved[k] != v for k,v in packet.items()):
                    raise RuntimeError(f"Interrupted or mismatched submission; review {step}")
                reply = json.loads(receipt.read_bytes())
            else:
                write_json(attempt, {**packet, "submitted_utc":datetime.now(timezone.utc).isoformat()})
                reply = agent.decide(prompt, images)
                write_json(receipt, reply)
            choice = (reply.get("action") or {}).get("action")
            if (choice not in ("release","hold") or not reply.get("usage") or "failure" in reply
                    or reply.get("receipt",{}).get("usage") != reply["usage"]):
                raise RuntimeError(f"Review the real response before continuing {step}")
            release = choice == "release"
            if early:
                first_hash, first_release, first_images, first_metadata = raw_hash, release, paths, record
            return release

        row = sim.simulate((world["seed"],world["stiffness"],22,mode,None), decide_release=decide)
        branches.append(row)
        write_json(folder / (mode+"-physics.json"), row)
    if branches[0]["gate2_state_sha256"] != branches[1]["gate2_state_sha256"]:
        raise ValueError("The shared first decision did not produce matched physical trajectories")
    write_json(folder / "result.json",branches)
    return branches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    worlds = schedule()
    if not args.live:
        print(json.dumps(worlds)); return
    RUN.mkdir(exist_ok=True)
    protocol = {"worlds":worlds, "backend":"chatgpt_subscription_codex_cli", "goal":GOAL,
                "schema":SCHEMA, "model":"gpt-6.2-astra", "reasoning_effort":"xhigh",
                "first_decision":"shared within scene", "registered_primary_slots":0}
    with (RUN/"run.lock").open("a") as lock, tempfile.TemporaryDirectory(prefix="astra-controller-") as td:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = RUN / "manifest.json"
        if manifest.exists() and json.loads(manifest.read_bytes()) != protocol:
            raise ValueError("The saved experiment has a different protocol")
        write_json(manifest, protocol)
        agent = policy(Path(td), GOAL, SCHEMA)
        rows = []
        for n, world in enumerate(worlds,1):
            folder = RUN / f"scene-{n:02d}"
            folder.mkdir(exist_ok=True)
            rows.extend(execute(world,folder,agent))
            print(f"Completed scene {n}/{len(worlds)}",flush=True)
        write_json(RUN/"results.json",rows)


if __name__ == "__main__":
    main()
