"""Run matched SO-ARM101 episodes using the signed-in ChatGPT Codex CLI."""
import argparse
import hashlib
import fcntl
import json
import os
import random
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))

from pilot import EpisodeKey, SPACING, VISIBILITY
from pilot_console import Bench
from skillbook import ACTIONS, OBSERVATIONS, Skillbook

MODEL = "gpt-6.2-astra"
EFFORT = "xhigh"
CANDIDATE_SKILLS = [*OBSERVATIONS, *ACTIONS, "select_kit"]
# The same instruction prefix is sent in every experimental condition.
INSTRUCTIONS = """You are the closed-loop decision policy for a physical robot simulation.
You receive a goal, commands, calibrated proprioception and sensor observations.
Return the next action as one JSON object. Never use any tools or external evidence.
The harness will execute the returned skill and send its observed result on the next turn.
Base your decisions on the goal, the supplied history, and the available observations.
A new observation advances the simulator. Choose to observe, move, change the grip,
finish, or give up. Do not declare completion until the available evidence supports it.
Avoid collisions and don't use the gripper to push the other container.
All poses use the base coordinate frame. TCP is the midpoint of the two pad crowns.
Optical axes in a camera packet are stored as columns [image-right, image-up, camera-back]
of a 3x3 rotation. A centered image ray at pixel (u,v) has camera coordinates
[(u-width/2)/fx, (height/2-v)/fy, -1] and can be intersected with a known plane.
The tabletop is level. The fixed receiving tray center in this fixture is x=0.205 m,
y=-0.076 m and its top surface is z=-0.00363 m. Both square pilot containers are
30 mm by 26 mm and 44 mm tall. Their poses, identity and temperatures vary.
A blank sensor packet is a valid motion result. Some sensors have invalid or stale readings.
Tilt is departure from vertical in the radial plane; negative tilt leans the hand
toward the robot base. The available XYZ envelope varies with tilt. An IK error
rejects the command before motion. Use the reported robot state and reconsider
the target or tilt rather than treating the error vector as physical movement.
Images are attached in the order of the numbered attachment references. They may be anisotropic.
"""
SCHEMA = {
    "type": "object",
    "properties": {
        "skill": {"type": "string", "enum": CANDIDATE_SKILLS},
        "xyz_m": {"type": ["array", "null"], "items": {"type": "number"}},
        "tilt_deg": {"type": ["number", "null"]},
        "roll_deg": {"type": ["number", "null"]},
        "gap_mm": {"type": ["number", "null"]},
        "choices": {"type": ["array", "null"], "items": {"type": "string", "enum": list(OBSERVATIONS)}},
        "valid_facts": {"type": ["array", "null"], "items": {"type": "string"}},
    },
    "additionalProperties": False,
}
SCHEMA["required"] = list(SCHEMA["properties"])


def write_json(path, data):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    temp.replace(path)


def prompt_payload(greeting, history, current):
    """Replace local paths with monotonic attachment numbers, retaining raw artifacts locally."""
    attachments = []

    def pack(value):
        if isinstance(value, list):
            return [pack(v) for v in value]
        if not isinstance(value, dict):
            return value
        record = {}
        for key, item in value.items():
            if key == "image":
                attachments.append(Path(item))
                record["attachment"] = len(attachments)
            else:
                record[key] = pack(item)
        return record

    payload = pack({"mission": greeting, "earlier_public_turns": history, "latest_observation": current})
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")), attachments


class Astra:
    def __init__(self, directory, timeout):
        self.directory = directory
        self.timeout = timeout
        schema = directory / "schema.json"
        instructions = directory / "instructions.txt"
        write_json(schema, SCHEMA)
        instructions.write_text(INSTRUCTIONS)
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
        command = [*self.command, *(f"--image={img}" for img in images), "-"]
        started = monotonic()
        try:
            response = subprocess.run(command, input=prompt, capture_output=True, text=True,
                                      timeout=self.timeout, env=self.env)
            stdout = response.stdout
            returncode = response.returncode
        except subprocess.TimeoutExpired as error:
            stdout = (error.stdout or b"").decode(errors="replace")
            returncode = None
        audit = {"wall_s": monotonic()-started, "usage": None}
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


def simulate(key, condition, folder, agent, call_limit, history_turns):
    folder.mkdir()
    captures = folder / "observations"
    captures.mkdir()
    bench = Bench(key, captures)
    book = Skillbook(bench, condition)
    outcome = {"outcome": "timeout", "reason": "call_limit"}
    try:
        greeting = book.greeting()
        current = greeting.pop("initial", None) or {"robot": greeting["robot"], "sensors": {}}
        initial_time = current.get("sim_t_s", bench.data.time)
        turns = []
        public = []
        previous_attempt = None
        repeated = 0
        retried = False
        for idx in range(call_limit):
            history = public[-history_turns:] if condition != "D" else []
            prompt, images = prompt_payload(greeting, history, current)
            request_record = {
                "index": idx+1, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "image_files": [str(img.relative_to(folder)) for img in images],
                "image_sha256": [hashlib.sha256(img.read_bytes()).hexdigest() for img in images],
                "retained_turns": len(history), "omitted_turns": len(public)-len(history),
            }
            write_json(folder / f"prompt-{idx + 1:03d}.json", json.loads(prompt))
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
            repeated = repeated + 1 if command == previous_attempt else 1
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


def matched_plan(seed_start, seeds_per_stratum, strata, conditions):
    rng = random.Random(seed_start)
    plan = []
    cycle = list(conditions)
    rng.shuffle(cycle)
    for i, (visibility, spacing) in enumerate(strata):
        start = seed_start + i * seeds_per_stratum
        phases = [(i*seeds_per_stratum+j) % len(cycle) for j in range(seeds_per_stratum)]
        rng.shuffle(phases)
        for offset, phase in enumerate(phases):
            order = cycle[phase:] + cycle[:phase]
            plan.extend((EpisodeKey(start+offset, visibility, spacing), condition) for condition in order)
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New results directory")
    parser.add_argument("--seed-start", type=int, default=2026120201)
    parser.add_argument("--seeds-per-stratum", type=int, default=3)
    parser.add_argument("--condition", default="AC", choices=("AC", "ABCD"))
    parser.add_argument("--one-stratum", nargs=2, metavar=("VISIBILITY", "SPACING"))
    parser.add_argument("--call-limit", type=int, default=30)
    parser.add_argument("--decision-timeout", type=float, default=240.)
    parser.add_argument("--history-turns", type=int, default=5)
    parser.add_argument("--engineering", action="store_true", help="Exclude seen seeds from the held-out study")
    parser.add_argument("--resume", action="store_true", help="Continue at the next previously unstarted episode")
    parser.add_argument("--plan-only", action="store_true", help="Print the fixed schedule without using ChatGPT")
    args = parser.parse_args()
    if min(args.seed_start, args.seeds_per_stratum, args.history_turns, args.call_limit, args.decision_timeout) <= 0:
        parser.error("Simulation, history and episode limits must be positive")
    strata = [tuple(args.one_stratum)] if args.one_stratum else [(v,s) for v in VISIBILITY for s in SPACING]
    if any(v not in VISIBILITY or s not in SPACING for v,s in strata):
        parser.error("Unknown scene stratum")
    plan = matched_plan(args.seed_start, args.seeds_per_stratum, strata, args.condition)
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
        "call_limit": args.call_limit, "decision_timeout_s": args.decision_timeout,
        "identical_action_limit": 5, "wall_timeout_retries": 1, "history_turns": args.history_turns,
        "codex_version": subprocess.check_output(["codex", "--version"], text=True).strip(),
        "environment_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD:environment"], cwd=ROOT, text=True).strip(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "plan": plan_rows,
    }
    with (folder / "run.lock").open("a") as lock, tempfile.TemporaryDirectory(prefix="astra-controller-") as work:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest_path = folder / "manifest.json"
        if args.resume:
            existing = json.loads(manifest_path.read_text())
            if any(existing.get(key) != value for key,value in manifest.items()):
                parser.error("Resume parameters or runner revision differ from the original manifest")
        else:
            manifest["created_utc"] = datetime.now(timezone.utc).isoformat()
            write_json(manifest_path, manifest)
            (folder / "instructions.txt").write_text(INSTRUCTIONS)
            write_json(folder / "schema.json", SCHEMA)
        agent = Astra(Path(work), args.decision_timeout)
        for key, condition in plan:
            case = folder / f"{key.seed}-{condition}"
            if args.resume and case.exists():
                if not (case / "result.json").exists():
                    parser.error(f"{case.name} has a partial ledger. Retain it before any new attempt.")
                continue
            result = simulate(key, condition, case, agent, args.call_limit, args.history_turns)
            if result["outcome"] == "infrastructure_error":
                print("Stopped before subsequent episodes. Inspect the failed turn's log.", flush=True)
                return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
