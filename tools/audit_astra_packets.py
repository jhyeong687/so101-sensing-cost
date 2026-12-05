"""Verify recorded observations, attachment bytes and usage at the model boundary."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

from PIL import Image

from run_astra_study import OBSERVATIONS, prompt_payload

CHANNELS = {ch for group in OBSERVATIONS.values() for ch in group}
PRIVATE = {"seed", "condition", "sample", "visibility", "spacing", "warm_index", "warm_C",
           "ambient_C", "terminal", "success", "thermal_profile", "image", "image_files"}


def walk_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from walk_keys(v)
    elif isinstance(node, list):
        for value in node:
            yield from walk_keys(value)


def local_raw(sample, case):
    # Make copied evidence auditable even when its original absolute paths are unavailable.
    for record in sample.get("sensors", {}).values():
        if "image" in record:
            record["image"] = str(case / "observations" / Path(record["image"]).name)
    return sample


def case_paths(folder, manifest):
    if manifest.get("backend") != "direct_responses":
        return sorted(folder.glob("*-?"))
    planned = set()
    for row in manifest["plan"]:
        task, seed, arm = row["task"], str(row["seed"]), row["arm"]
        if not task.isidentifier() or not seed.isdigit() or arm not in ("A", "C", "E"):
            raise ValueError("Invalid registered case path")
        path = folder / task / f"{seed}-{arm}"
        if path in planned:
            raise ValueError(f"Duplicate registered case {path.relative_to(folder)}")
        planned.add(path)
    unexpected = {p.parent for p in folder.glob("*/*/attempts.jsonl")} - planned
    if unexpected:
        raise ValueError("Direct ledger outside the registered plan")
    return sorted(planned)


def direct_wire_digest(manifest, instructions, schema, text, images):
    # Rebuild the actual JSON bytes independently of the transport, including attachment order.
    content = [{"type": "input_text", "text": text}]
    for path in images:
        content.append({"type": "input_image", "detail": manifest["image_detail"],
                        "image_url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")})
    payload = {"model": manifest["model"], "instructions": instructions,
               "input": [{"role": "user", "content": content}],
               "text": {"format": {"type": "json_schema", "name": "robot_action", "schema": schema, "strict": True}},
               "store": False, "service_tier": manifest["service_tier"], "reasoning": {"effort": manifest["effort"]},
               "prompt_cache_options": {"ttl": manifest["cache_ttl"]}, "max_output_tokens": manifest["max_output_tokens"]}
    wire = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(wire).hexdigest()


def direct_usage(receipt):
    raw = receipt["usage"]
    inputs = raw.get("input_tokens_details") or {}
    outputs = raw.get("output_tokens_details") or {}
    return {"input_tokens": raw.get("input_tokens"), "output_tokens": raw.get("output_tokens"),
            "cached_input_tokens": inputs.get("cached_tokens"), "cache_write_input_tokens": inputs.get("cache_write_tokens"),
            "reasoning_output_tokens": outputs.get("reasoning_tokens")}


def audit(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    totals = dict(attempts=0, png_references=0, taxel_arrays=0, receipts=0, in_flight=0)
    direct = manifest.get("backend") == "direct_responses"
    cases = case_paths(folder, manifest)
    if direct:
        totals.update(assigned_cases=len(cases), captured_cases=0, verified_wire_requests=0)
    for case in cases:
        attempts = case / "attempts.jsonl"
        if not attempts.is_file():
            continue
        ledger = case / "turns.jsonl"
        turns = [json.loads(line) for line in ledger.read_text().splitlines()] if ledger.exists() else []
        initial = case / "initial-observation.json"
        if not initial.is_file():
            raise ValueError(f"Raw initial packet unavailable for independent reconstruction: {case.name}")
        current = local_raw(json.loads(initial.read_text()), case)
        history = []
        condition = case.name[-1]
        schema_files = manifest.get("response_schema_files")
        if direct:
            totals["captured_cases"] += 1
            contract = case.parent / "contracts" / condition
            instructions = (contract / "instructions.txt").read_text()
            schema_bytes = (contract / "schema.json").read_bytes()
            schema_digest = hashlib.sha256(schema_bytes).hexdigest()
            schema = json.loads(schema_bytes)
        elif schema_files is not None:
            schema_name = schema_files[condition]
            if schema_name != Path(schema_name).name:
                raise ValueError(f"Invalid response schema path for {condition}")
            schema_digest = hashlib.sha256((folder / schema_name).read_bytes()).hexdigest()
        captured = attempts.read_text().splitlines()
        if len(turns) > len(captured) or len(captured) - len(turns) > 1:
            raise ValueError(f"Unmatched request and turn ledger lengths in {case.name}")
        for i, line in enumerate(captured):
            attempt = json.loads(line)
            assert attempt["index"] == i + 1
            if (direct or schema_files is not None) and attempt.get("response_schema_sha256") != schema_digest:
                raise ValueError(f"Response schema mismatch in {case.name}, call {i+1}")
            prompt = json.loads((case / f"prompt-{i+1:03d}.json").read_text())
            assert not PRIVATE.intersection(walk_keys(prompt))
            retained = history[-manifest["history_turns"]:] if condition != "D" else []
            text, images = prompt_payload(prompt["mission"], retained, current,
                                         case / "atlases" if manifest.get("image_mode", "native_attachments") == "packet_atlas" else None,
                                         manifest["history_media"], manifest.get("sparse_touch", False))
            assert json.loads(text) == prompt
            assert hashlib.sha256(text.encode()).hexdigest() == attempt["prompt_sha256"]
            assert [p.relative_to(case).as_posix() for p in images] == attempt["image_files"]
            assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in images] == attempt["image_sha256"]
            totals["attempts"] += 1
            totals["png_references"] += len(images)
            obs = prompt["latest_observation"]
            if condition == "A":
                assert set(obs["sensors"]) == CHANNELS
            observations = [(obs, current), *((pack["observation"], raw["observation"])
                for pack, raw in zip(prompt["earlier_public_turns"], retained, strict=True))]
            for encoded, raw in observations:
                for ch, sample in encoded.get("sensors", {}).items():
                    source = raw["sensors"][ch]
                    assert sample["t_s"] == source["t_s"]
                    if "attachment" in sample:
                        assert 1 <= sample["attachment"] <= len(images)
                        with Image.open(images[sample["attachment"]-1]) as page, Image.open(source["image"]) as original:
                            tile = page
                            if "tile_px" in sample:
                                x,y,w,h = sample["tile_px"]
                                tile = page.crop((x,y,x+w,y+h))
                            assert tile.size == original.size and tile.convert("RGB").tobytes() == original.convert("RGB").tobytes()
                    if "nonzero_index_Fx_Fy_Fz_N" in sample:
                        array = [[0.,0.,0.] for _ in range(sample["taxel_count"])]
                        for j, *vec in sample["nonzero_index_Fx_Fy_Fz_N"]:
                            array[j] = vec
                        assert len(array) == 77 and array == source["xyz_N"]
                        totals["taxel_arrays"] += 1
            if i >= len(turns):
                totals["in_flight"] += 1
                continue
            turn = turns[i]
            for field, expected in attempt.items():
                if turn.get(field) != expected:
                    raise ValueError(f"Attempt/turn mismatch ({field}) in {case.name}, call {i+1}")
            generation_fields = ("generation_submitted_utc", "generation_wall_s", "wire_sha256", "receipt")
            if direct and any(field in turn for field in generation_fields):
                if not turn.get("generation_submitted_utc"):
                    raise ValueError(f"Missing direct submission time in {case.name}, call {i+1}")
                if direct_wire_digest(manifest, instructions, schema, text, images) != turn.get("wire_sha256"):
                    raise ValueError(f"Direct request body mismatch in {case.name}, call {i+1}")
                totals["verified_wire_requests"] += 1
            if turn.get("usage") is not None:
                usage = turn["usage"]
                expected_usage = direct_usage(turn["receipt"]) if direct else turn["receipt"]["usage"]
                if expected_usage != usage:
                    raise ValueError(f"Usage receipt mismatch in {case.name}, call {i+1}")
                reasoning, output = usage.get("reasoning_output_tokens"), usage.get("output_tokens")
                if reasoning is not None and (output is None or reasoning > output):
                    raise ValueError("Invalid reasoning-token count")
                if type(usage.get("input_tokens")) is int and type(output) is int:
                    totals["receipts"] += 1
            if turn["result"].get("infrastructure_retry"):
                continue
            history.append({"observation":current,"action":turn.get("action")})
            current = local_raw(turn["result"], case)
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.folder.resolve()), indent=2))
