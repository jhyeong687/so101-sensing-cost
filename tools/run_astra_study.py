"""Run matched SO-ARM101 episodes using the signed-in ChatGPT Codex CLI."""
import argparse
import hashlib
import fcntl
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))

from pilot import EpisodeKey, SPACING, VISIBILITY
from lab_tasks import PULSE_PROFILES
from pilot_console import Bench
from skillbook import ACTIONS, OBSERVATIONS, Skillbook

MODEL = "gpt-6.2-astra"
EFFORT = "xhigh"
SCHEMA_FILES = {"A": "schema.json", "C": "schema.json", "B": "schema-kit.json",
                "D": "schema-facts.json", "E": "schema-observe-after.json"}
# The same instruction prefix is sent in every experimental condition.
INSTRUCTIONS = """You are the closed-loop decision policy for a physical robot simulation.
You receive a goal, commands, calibrated proprioception and sensor observations.
Return the next action as one JSON object. Never use any tools or external evidence.
The harness will execute the returned skill and send its observed result on the next turn.
Base your decisions on the goal, the supplied history, and the available observations.
A new observation advances the simulator. Choose to observe, move, change the grip,
finish, or give up. Do not declare completion until the available evidence supports it.
Avoid collisions.
All poses use the base coordinate frame. TCP is the midpoint of the two pad crowns.
Optical axes in a camera packet are stored as columns [image-right, image-up, camera-back]
of a 3x3 rotation. A centered image ray at pixel (u,v) has camera coordinates
[(u-width/2)/fx, (height/2-v)/fy, -1] and can be intersected with a known plane.
The tabletop is level. Use only the calibration supplied for this fixture.
A blank sensor packet is a valid motion result. Some sensors have invalid or stale readings.
Tilt is departure from vertical in the radial plane; negative tilt leans the hand
toward the robot base. The available XYZ envelope varies with tilt. An IK error
rejects the command before motion. Use the reported robot state and reconsider
the target or tilt rather than treating the error vector as physical movement.
Images are attached in the order of the numbered attachment references. They may be anisotropic.
When an attachment contains several panels, each tile_px in the observation is
[x, y, width, height] inside that image. Subtract the tile origin before using
the sensor's optical calibration. Channel names are printed outside the tiles.
"""
COMMON_PROPERTIES = {
    "skill": {"type": "string", "enum": [*OBSERVATIONS, *ACTIONS]},
    "xyz_m": {"type": ["array", "null"], "items": {"type": "number"}},
    "tilt_deg": {"type": ["number", "null"]},
    "roll_deg": {"type": ["number", "null"]},
    "gap_mm": {"type": ["number", "null"]},
}


@dataclass(frozen=True)
class DropperKey:
    seed: int
    spring: str
    position: str
    task: str = "dropper"

    @property
    def fixture_profile(self):
        return f"{self.spring}_{self.position}"


@dataclass(frozen=True)
class ThermalKey:
    seed: int
    thermal_profile: str
    task: str = "thermal_window"


def write_json(path, data):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    temp.replace(path)


def image_packet(paths, folder):
    """A lossless RGB atlas of one observation's images, with no labels inside tiles."""
    signature = hashlib.sha256()
    tiles = {}
    margin = 20
    x = y = row_height = width = 0
    for i, (channel, path) in enumerate(paths):
        signature.update(channel.encode()+b"\0"+path.read_bytes())
        with Image.open(path) as source:
            w,h = source.size
        if i % 2 == 0:
            if i:
                y += row_height
            x = row_height = 0
        tiles[channel] = [x,y+margin,w,h]
        x += w
        row_height = max(row_height,h+margin)
        width = max(width,x)
    filename = folder / (signature.hexdigest() + ".png")
    if not filename.exists():
        atlas = Image.new("RGB",(width,y+row_height),"#111714")
        draw = ImageDraw.Draw(atlas)
        for channel,path in paths:
            x,y,_,_ = tiles[channel]
            with Image.open(path) as source:
                atlas.paste(source.convert("RGB"),(x,y))
            draw.text((x+4,y-margin+4),channel,fill="white")
        atlas.save(filename)
    return filename, tiles


def prompt_payload(greeting, history, current, atlas_folder=None, history_media="replay", sparse_touch=False):
    """Replace local paths with monotonic attachment numbers, retaining raw artifacts locally."""
    attachments = []

    def pack(value):
        if isinstance(value, list):
            return [pack(v) for v in value]
        if not isinstance(value, dict):
            return value
        record = {}
        for key, item in value.items():
            if key == "xyz_N" and sparse_touch:
                record["taxel_count"] = len(item)
                record["nonzero_index_Fx_Fy_Fz_N"] = [[i, *v] for i, v in enumerate(item) if any(v)]
            elif key == "image":
                attachments.append(Path(item))
                record["attachment"] = len(attachments)
            elif key == "sensors" and atlas_folder is not None:
                paths = [(name, Path(obs["image"])) for name,obs in item.items() if "image" in obs]
                if len(paths) < 2:
                    record[key] = pack(item)
                    continue
                atlas,tiles = image_packet(paths,atlas_folder)
                attachments.append(atlas)
                record[key] = {
                    name: ({**{k:v for k,v in obs.items() if k!="image"},
                            "attachment":len(attachments), "tile_px":tiles[name]}
                           if name in tiles else pack(obs))
                    for name,obs in item.items()
                }
            else:
                record[key] = pack(item)
        return record

    if history_media in ("latest", "last_seen"):
        seen = set(current.get("sensors", {}))
        short_history = []
        for turn in reversed(history):
            previous = turn["observation"]
            sensors = {}
            for name, sample in previous.get("sensors", {}).items():
                sensors[name] = sample if history_media == "last_seen" and name not in seen else {"t_s": sample["t_s"]}
                seen.add(name)
            short_history.append({**turn, "observation": {**previous, "sensors": sensors}})
        history = short_history[::-1]
    payload = pack({"mission": greeting, "earlier_public_turns": history, "latest_observation": current})
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")), attachments


def decision_contract(task, heat_timing, select_heat_detail, condition):
    """Both transports expose the same task instructions and action schema."""
    properties = dict(COMMON_PROPERTIES)
    if condition == "E":
        properties["observe_after"] = {
            "type": ["array", "null"], "items": {"type": "string", "enum": list(OBSERVATIONS)}
        }
    if condition == "B":
        properties["skill"] = {"type": "string", "enum": [*OBSERVATIONS, *ACTIONS, "select_kit"]}
        properties["choices"] = {"type": ["array", "null"], "items": {"type": "string", "enum": list(OBSERVATIONS)}}
    if condition == "D":
        properties["valid_facts"] = {"type": ["array", "null"], "items": {"type": "string"}}
    instructions_text = INSTRUCTIONS
    if task == "thermal_window":
        properties["at_s"] = {"type": ["number", "null"]}
        if heat_timing == "event":
            properties["roi_at_least_C"] = {"type": ["number", "null"]}
        if select_heat_detail:
            properties["detail"] = {"type": ["string", "null"], "enum": ["full", "cup_roi", None]}
    elif task == "dropper":
        instructions_text += ("The fixed-dose fixture has two opposing spring buttons centered at "
                              "z=0.057 m above the base coordinate origin. The drop lands below its outlet. "
                              "The fixture position and spring resistance vary. Aim the pad faces at the buttons.\n")
    else:
        dimensions = ("Both cans are approximately 32 mm in diameter and 56 mm high. "
                      "Avoid permanently denting either can. " if task == "can_transfer" else
                      "Both square pilot containers are 30 by 26 by 44 mm. ")
        instructions_text += ("The fixed tray center is (0.205, -0.076) m with top surface z=-0.00363 m. "
                              + dimensions + "Their poses, identity and temperatures vary. "
                              "Do not push the other container with the gripper.\n")
    schema = {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return instructions_text, schema


class Astra:
    def __init__(self, directory, timeout, task="warm_transfer", heat_timing="event", select_heat_detail=False, condition="A"):
        self.directory = directory
        self.timeout = timeout or None
        schema = directory / SCHEMA_FILES[condition]
        instructions = directory / "instructions.txt"
        instructions_text, specification = decision_contract(task, heat_timing, select_heat_detail, condition)
        write_json(schema, specification)
        self.schema_sha256 = hashlib.sha256(schema.read_bytes()).hexdigest()
        instructions.write_text(instructions_text)
        # Use the user's existing subscription and a separate, stateless session per decision.
        # Do not expose the experiment tree, other trials, or operator logs as tools.
        self.command = [
            "codex", "-a", "never", "exec", "--ignore-user-config", "--ignore-rules",
            "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-C", str(directory),
            "-m", MODEL, "-c", f'model_reasoning_effort="{EFFORT}"', "-c", 'web_search="disabled"',
            "-c", 'forced_login_method="chatgpt"', "-c", "memories.use_memories=false",
            "-c", "memories.generate_memories=false", "-c", "features.omit_skill_descriptions=true",
            "-c", "hide_agent_reasoning=true", "-c", "suppress_unstable_features_warning=true",
            "-c", f"model_instructions_file={json.dumps(str(instructions))}",
            "--disable", "shell_tool", "--disable", "view_image", "--disable", "multi_agent",
            "--disable", "plugins", "--disable", "skill_search", "--disable", "sleep_tool",
            "--output-schema", str(schema), "--json",
        ]
        self.env = {key: value for key, value in os.environ.items() if key not in ("OPENAI_API_KEY", "CODEX_API_KEY")}

    def decide(self, prompt, images):
        # Neutral filenames keep the scene seed and comparison arm out of CLI attachment labels.
        attachment_dir = self.directory / "attachments"
        attachment_dir.mkdir(exist_ok=True)
        files = []
        for i, img in enumerate(images, start=1):
            path = attachment_dir / f"view-{i:02d}.png"
            shutil.copyfile(img, path)
            files.append(path)
        command = [*self.command, *(f"--image={img}" for img in files), "-"]
        started = monotonic()
        try:
            response = subprocess.run(command, input=prompt, capture_output=True, text=True,
                                      timeout=self.timeout, env=self.env)
            stdout = response.stdout
            stderr = response.stderr
            returncode = response.returncode
        except subprocess.TimeoutExpired as error:
            stdout = (error.stdout or b"").decode(errors="replace")
            stderr = (error.stderr or b"").decode(errors="replace")
            returncode = None
        audit = {"wall_s": monotonic()-started, "usage": None,
                 "finished_utc": datetime.now(timezone.utc).isoformat(),
                 "transport_status_codes": sorted(set(re.findall(r"(?i)(?:status(?: code)?[ :=]+|HTTP[/0-9.]* |unexpected status )(429|500|502|503|504)\b", stderr)))}
        try:
            lines = stdout.splitlines()
            if returncode is None and not stdout.endswith("\n"):
                lines = lines[:-1]
            events = [json.loads(line) for line in lines if line.startswith("{")]
            finished = [event for event in events if event.get("type") == "turn.completed"]
            messages = [event["item"] for event in events if event.get("type") == "item.completed"]
            audits = [event["item"].get("type") for event in events
                      if event.get("type") in ("item.started", "item.updated", "item.completed")]
            if finished:
                audit["receipt"] = {"type": finished[-1]["type"], "usage": finished[-1].get("usage")}
                audit["usage"] = finished[-1].get("usage")
            audit["event_types"] = sorted(set(t for t in audits if t))
            warnings = [item.get("message", "") for item in messages if item.get("type") == "error"]
            if warnings:
                audit["warnings"] = warnings
            if returncode or not finished:
                audit["failure"] = "decision_wall_timeout" if returncode is None else "model_runner_failed"
                audit["messages"] = [event.get("message", event.get("error")) for event in events
                                     if event.get("type") in ("error", "turn.failed")]
                return audit
            if any(t not in ("reasoning", "agent_message", "error") for t in audit["event_types"]):
                audit["failure"] = "out_of_protocol_tool_attempt"
                return audit
            answer = next(item["text"] for item in reversed(messages) if item.get("type") == "agent_message")
            audit["response"] = answer
            request = json.loads(answer)
            if not isinstance(request, dict):
                raise ValueError("Expected action object")
            audit["action"] = {key: value for key, value in request.items() if value is not None}
        except (ValueError, KeyError, StopIteration, TypeError):
            audit["failure"] = "invalid_action_format"
        return audit


def simulate(key, condition, folder, agent, call_limit, history_turns, image_mode, heat_timing="event", history_media="replay", select_heat_detail=False, sparse_touch=False):
    folder.mkdir()
    captures = folder / "observations"
    captures.mkdir()
    atlases = folder / "atlases" if image_mode=="packet_atlas" else None
    if atlases is not None:
        atlases.mkdir()
    task = getattr(key, "task", None)
    bench = Bench(key, captures, task=task, thermal_profile=getattr(key, "fixture_profile", getattr(key, "thermal_profile", "warming")))
    book = Skillbook(bench, condition, task, heat_timing, select_heat_detail)
    outcome = {"outcome": "timeout", "reason": "call_limit"}
    try:
        greeting = book.greeting()
        if sparse_touch:
            greeting["equipment"]["tactile_encoding"] = ("Zero-based taxel index and Fx,Fy,Fz in N. "
                "Unlisted taxels are exactly (0,0,0) at transmitted precision.")
        current = greeting.pop("initial", None) or {"robot": greeting["robot"], "sensors": {}}
        write_json(folder / "initial-observation.json", current)
        initial_time = current.get("sim_t_s", bench.data.time)
        turns = []
        public = []
        previous_attempt = None
        repeated = 0
        retried = False
        for idx in range(call_limit):
            prepare_start = monotonic()
            history = public[-history_turns:] if condition != "D" else []
            prompt, images = prompt_payload(greeting, history, current, atlases, history_media, sparse_touch)
            request_record = {
                "submitted_utc": datetime.now(timezone.utc).isoformat(),
                "index": idx+1, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "response_schema_sha256": agent.schema_sha256,
                "image_files": [str(img.relative_to(folder)) for img in images],
                "image_sha256": [hashlib.sha256(img.read_bytes()).hexdigest() for img in images],
                "retained_turns": len(history), "omitted_turns": len(public)-len(history),
            }
            write_json(folder / f"prompt-{idx + 1:03d}.json", json.loads(prompt))
            request_record["prepare_wall_s"] = monotonic() - prepare_start
            with (folder / "attempts.jsonl").open("a") as attempts:
                attempts.write(json.dumps(request_record, ensure_ascii=False, allow_nan=False) + "\n")
            call = agent.decide(prompt, images)
            call.update(request_record)
            action = call.get("action")
            print(f"{folder.name} #{idx + 1:02d} {action or call.get('failure')} "
                  f"{call['wall_s']:.2f}s", flush=True)
            t0 = bench.data.time
            physics_wall_start = monotonic()
            retry = not retried and idx+1 < call_limit and call.get("failure") == "decision_wall_timeout"
            if "failure" in call and call["failure"] != "invalid_action_format":
                result = {"infrastructure_retry": retry}
                if not retry:
                    outcome = {"outcome": "infrastructure_error", "reason": call["failure"]}
            else:
                try:
                    if action is None:
                        raise ValueError("Return a valid JSON action in the required schema")
                    result = book.step(action)
                except (ValueError, KeyError, TypeError) as error:
                    result = {"error": str(error), "robot": bench.robot_state(),
                              "sensors": current.get("sensors", {}) if condition in ("A","B") else {}}
                    if condition == "D":
                        result["valid_facts"] = book.memory
            call.update(result=result, local_s=monotonic()-physics_wall_start,
                        simulation_before_s=round(t0, 6), simulation_after_s=round(bench.data.time, 6))
            turns.append(call)
            with (folder / "turns.jsonl").open("a") as log:
                log.write(json.dumps(call, ensure_ascii=False, allow_nan=False) + "\n")
            if retry:
                retried = True
                continue
            retried = False
            if outcome["outcome"] == "infrastructure_error":
                break
            if result.get("terminal"):
                outcome = {"outcome": "success" if result["success"] else "failed",
                           "reason": result["reason"]}
                break
            command = {k:v for k,v in action.items() if k != "valid_facts"} if action else None
            advancing_look = task == "thermal_window" and command and command.get("skill") in OBSERVATIONS and bench.data.time > t0
            repeated = repeated + 1 if command == previous_attempt else 1
            if advancing_look:
                repeated = 0
            previous_attempt = command
            if repeated >= 5:
                outcome = {"outcome": "timeout", "reason": "five_identical_consecutive_actions"}
                break
            public.append({"observation": current, "action": action})
            current = result
        outcome.update(key=asdict(key), condition=condition, calls=len(turns),
                       simulation_s=round(bench.data.time-initial_time, 6))
        write_json(folder / "result.json", outcome)
        print(f"{folder.name}: {outcome['outcome']} / {outcome['reason']}", flush=True)
        return outcome
    finally:
        bench.camera.close()


def matched_plan(seed_start, seeds_per_stratum, strata, conditions, key_type=EpisodeKey):
    rng = random.Random(seed_start)
    plan = []
    cycle = list(conditions)
    rng.shuffle(cycle)
    for i, stratum in enumerate(strata):
        start = seed_start + i * seeds_per_stratum
        phases = [(i*seeds_per_stratum+j) % len(cycle) for j in range(seeds_per_stratum)]
        rng.shuffle(phases)
        for offset, phase in enumerate(phases):
            order = cycle[phase:] + cycle[:phase]
            plan.extend((key_type(start+offset, *stratum), condition) for condition in order)
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New results directory")
    parser.add_argument("--seed-start", type=int, default=2026120201)
    parser.add_argument("--seeds-per-stratum", type=int, default=3)
    parser.add_argument("--condition", default="AC", choices=("A", "C", "E", "AC", "ACE", "ABCD"))
    parser.add_argument("--task", choices=("warm_transfer", "thermal_window", "dropper", "can_transfer"), default="warm_transfer")
    parser.add_argument("--heat-timing", choices=("timer", "event"), default="event")
    parser.add_argument("--select-heat-detail", action="store_true",
                        help="In the thermal-window extension, also let C/D choose a native cup ROI")
    parser.add_argument("--one-stratum", nargs=2, metavar=("VISIBILITY", "SPACING"))
    parser.add_argument("--call-limit", type=int, help="Default 30 for transport, 72 for a 12 s thermal window")
    parser.add_argument("--decision-timeout", type=float, default=0., help="Wall-clock limit per decision in seconds. Zero waits for the CLI to finish with no local deadline.")
    parser.add_argument("--history-turns", type=int, default=5)
    parser.add_argument("--history-media", choices=("replay", "latest", "last_seen"), default="replay",
                        help="Replay past packets, only their timestamps, or the most recent sample per channel across the history window")
    parser.add_argument("--sparse-touch", action="store_true", help="Losslessly omit all-zero taxels from each transmitted force array")
    parser.add_argument("--engineering", action="store_true", help="Exclude seen seeds from the held-out study")
    parser.add_argument("--resume", action="store_true", help="Continue at the next previously unstarted episode")
    parser.add_argument("--image-mode", choices=("native_attachments", "packet_atlas"), default="packet_atlas")
    parser.add_argument("--max-new-episodes", type=int, help="Yield the run lock after this many new terminal episodes; resume preserves the assigned order")
    parser.add_argument("--register-only", action="store_true", help="Write and verify the run manifest, instructions, and schema without sending a model request")
    parser.add_argument("--plan-only", action="store_true", help="Print the fixed schedule without using ChatGPT")
    parser.add_argument("--registered-feedback-study", action="store_true",
                        help="Use the task's exact scenes and arm order from the registered 48-slot feedback study")
    args = parser.parse_args()
    if args.call_limit is None:
        args.call_limit = 72 if args.task == "thermal_window" else 30
    if args.select_heat_detail and args.task != "thermal_window":
        parser.error("--select-heat-detail applies to thermal_window")
    if min(args.seed_start, args.seeds_per_stratum, args.history_turns, args.call_limit) <= 0 or args.decision_timeout < 0:
        parser.error("Simulation, history and episode limits must be positive")
    strata = [tuple(args.one_stratum)] if args.one_stratum else [(v,s) for v in VISIBILITY for s in SPACING]
    if any(v not in VISIBILITY or s not in SPACING for v,s in strata):
        parser.error("Unknown scene stratum")
    if args.registered_feedback_study:
        from run_registered_astra import episode_key, registration
        if (args.condition != "ACE" or args.one_stratum or args.engineering or args.history_turns != 5
                or args.image_mode != "native_attachments" or args.history_media != "last_seen"
                or not args.sparse_touch or args.heat_timing != "event" or args.decision_timeout
                or args.select_heat_detail != (args.task == "thermal_window")
                or args.call_limit != (72 if args.task == "thermal_window" else 30)):
            parser.error("Use the registered A/C/E observation, timing and call-limit settings")
        plan = [(episode_key(r), r["arm"]) for r in registration() if r["task"] == args.task]
    elif args.task == "thermal_window":
        if args.one_stratum:
            parser.error("--one-stratum selects warm-transfer geometry only")
        strata = [(profile,) for profile in PULSE_PROFILES]
        plan = matched_plan(args.seed_start, args.seeds_per_stratum, strata, args.condition, ThermalKey)
    elif args.task == "dropper":
        if args.one_stratum:
            parser.error("--one-stratum selects warm-transfer geometry only")
        strata = [(spring, pos) for spring in ("soft", "firm") for pos in ("left", "right")]
        plan = matched_plan(args.seed_start, args.seeds_per_stratum, strata, args.condition, DropperKey)
    else:
        plan = matched_plan(args.seed_start, args.seeds_per_stratum, strata, args.condition)
        if args.task == "can_transfer":
            plan = [(EpisodeKey(k.seed,k.visibility,k.spacing,"can"),c) for k,c in plan]
    plan_rows = [{**asdict(key), "condition": condition} for key, condition in plan]
    if args.plan_only:
        print(json.dumps(plan_rows, indent=2))
        return 0
    trust = subprocess.run(["codex", "login", "status"], capture_output=True, text=True, check=True)
    if "using ChatGPT" not in trust.stdout + trust.stderr:
        parser.error("This study uses an existing ChatGPT login")
    if not args.engineering and subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--", "environment"], cwd=ROOT
    ).returncode:
        parser.error("Commit the simulator configuration before running held-out scenes")
    folder = args.out.resolve()
    if not args.resume:
        folder.mkdir(parents=True)
    manifest = {
        "backend": "chatgpt_subscription_codex_cli",
        "model": MODEL, "reasoning_effort": EFFORT, "engineering": args.engineering,
        "call_limit": args.call_limit, "decision_timeout_s": args.decision_timeout or None,
        "identical_action_limit": 5, "wall_timeout_retries": int(args.decision_timeout > 0), "history_turns": args.history_turns,
        "image_mode": args.image_mode,
        "task": args.task, "heat_timing": args.heat_timing if args.task == "thermal_window" else None,
        "history_media": args.history_media,
        "select_heat_detail": args.select_heat_detail,
        "codex_version": subprocess.check_output(["codex", "--version"], text=True).strip(),
        "environment_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD:environment"], cwd=ROOT, text=True).strip(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "response_schema_files": {arm: SCHEMA_FILES[arm] for arm in args.condition},
        "plan": plan_rows,
    }
    if args.sparse_touch:
        manifest["sparse_touch"] = True
    with (folder / "run.lock").open("a") as lock, tempfile.TemporaryDirectory(prefix="astra-controller-") as work:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        agents = {arm: Astra(Path(work), args.decision_timeout, args.task, args.heat_timing,
                            args.select_heat_detail, condition=arm) for arm in args.condition}
        manifest_path = folder / "manifest.json"
        if args.resume:
            existing = json.loads(manifest_path.read_text())
            if any(existing.get(key) != value for key,value in manifest.items()):
                parser.error("Resume parameters or runner revision differ from the original manifest")
        else:
            manifest["created_utc"] = datetime.now(timezone.utc).isoformat()
            write_json(manifest_path, manifest)
            for filename in {"instructions.txt", *manifest["response_schema_files"].values()}:
                (folder / filename).write_bytes((Path(work) / filename).read_bytes())
        if args.register_only:
            return 0
        launched = 0
        for key, condition in plan:
            case = folder / f"{key.seed}-{condition}"
            if args.resume and case.exists():
                if not (case / "result.json").exists():
                    parser.error(f"{case.name} has a partial ledger. Retain it before any new attempt.")
                continue
            result = simulate(key, condition, case, agents[condition], args.call_limit, args.history_turns, args.image_mode,
                              args.heat_timing, args.history_media, args.select_heat_detail, args.sparse_touch)
            if result["outcome"] == "infrastructure_error":
                print("Stopped before subsequent episodes. Inspect the failed turn's log.", flush=True)
                return 2
            launched += 1
            if args.max_new_episodes and launched >= args.max_new_episodes:
                break
    return 0


if __name__ == "__main__":
    sys.exit(main())
