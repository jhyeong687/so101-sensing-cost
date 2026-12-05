"""Stateless Responses API transport. Reserve credit before each generation request."""
import base64
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from run_astra_study import EFFORT, MODEL, decision_contract, write_json
from summarize_astra_study import LONG_CONTEXT, RATE_LONG, RATE_SHORT, per_call

MAX_OUTPUT = 8192
NANO = 1_000_000_000


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def wire(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def project_key(env_file):
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            field, _, value = line.strip().removeprefix("export ").partition("=")
            if field.strip() == "OPENAI_API_KEY" and value.strip():
                return value.strip().strip("\"'")
    return os.getenv("OPENAI_API_KEY")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(endpoint, payload, key, trace):
    req = Request("https://api.openai.com/v1/responses" + endpoint, data=wire(payload),
                  headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                           "X-Client-Request-Id": trace})
    with build_opener(NoRedirect).open(req, timeout=None) as response:
        return json.load(response), response.headers.get("x-request-id")


class Budget:
    """Persistent reservations also cover interrupted requests that lack a usage receipt."""
    def __init__(self, path, remaining_credit, study_cap):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("""CREATE TABLE IF NOT EXISTS calls (
            trace TEXT PRIMARY KEY, episode TEXT NOT NULL, step INTEGER NOT NULL, started TEXT NOT NULL,
            reserved_nano INTEGER NOT NULL, estimated_nano INTEGER, request_id TEXT,
            response_id TEXT, usage_json TEXT, UNIQUE(episode, step))""")
        settled, = self.db.execute("SELECT COALESCE(SUM(estimated_nano),0) FROM calls").fetchone()
        self.cap = min(int(study_cap * NANO), settled + int(remaining_credit * NANO))

    def reserve(self, trace, episode, step, tokens):
        rates = RATE_LONG if tokens > LONG_CONTEXT else RATE_SHORT
        bound = (tokens * rates["cache_write"] + MAX_OUTPUT * rates["output"]) * 1000
        self.db.execute("BEGIN IMMEDIATE")
        try:
            used, = self.db.execute("SELECT COALESCE(SUM(COALESCE(estimated_nano,reserved_nano)),0) FROM calls").fetchone()
            if used + bound > self.cap:
                raise ValueError("study_budget_limit")
            self.db.execute("INSERT INTO calls(trace,episode,step,started,reserved_nano) VALUES(?,?,?,?,?)",
                            (trace, episode, step, timestamp(), bound))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def settle(self, trace, cost, request_id, response):
        amount = None if cost is None else int(cost * NANO)
        self.db.execute("""UPDATE calls SET estimated_nano=?,request_id=?,response_id=?,usage_json=?
                           WHERE trace=?""",
                        (amount, request_id, response.get("id"), json.dumps(response.get("usage")), trace))


class DirectAstra:
    def __init__(self, directory, task, arm, key, budget, episode):
        self.instructions, self.schema = decision_contract(task, "event", task == "thermal_window", arm)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "instructions.txt").write_text(self.instructions)
        write_json(directory / "schema.json", self.schema)
        self.schema_sha256 = hashlib.sha256((directory / "schema.json").read_bytes()).hexdigest()
        self.key, self.budget, self.episode = key, budget, episode
        self.step = 0

    def count_payload(self, prompt, images):
        content = [{"type": "input_text", "text": prompt}]
        for image in images:
            encoded = base64.b64encode(image.read_bytes()).decode("ascii")
            content.append({"type": "input_image", "detail": "high",
                            "image_url": "data:image/png;base64," + encoded})
        return {"model": MODEL, "instructions": self.instructions,
                "input": [{"role": "user", "content": content}],
                "text": {"format": {"type": "json_schema", "name": "robot_action",
                                    "schema": self.schema, "strict": True}}}

    def decide(self, prompt, images):
        self.step += 1
        trace = str(uuid4())
        started = monotonic()
        audit = {"backend": "direct_responses", "client_request_id": trace, "usage": None,
                 "transport_status_codes": []}
        stage = "encode"
        try:
            payload = self.count_payload(prompt, images)
            audit["encoding_s"] = monotonic() - started
            stage = "input_tokens"
            clock = monotonic()
            count, count_id = post("/input_tokens", payload, self.key, trace + "-count")
            audit.update(input_count_s=monotonic()-clock, input_count_request_id=count_id)
            tokens = count["input_tokens"]
            if type(tokens) is not int or tokens <= 0:
                raise ValueError("invalid_input_count")
            audit["counted_input_tokens"] = tokens
            stage = "budget"
            self.budget.reserve(trace, self.episode, self.step, tokens)
            stage = "generate"
            payload.update(store=False, service_tier="default", reasoning={"effort": EFFORT},
                           prompt_cache_options={"ttl": "30m"}, max_output_tokens=MAX_OUTPUT)
            audit["wire_sha256"] = hashlib.sha256(wire(payload)).hexdigest()
            clock = monotonic()
            audit["generation_submitted_utc"] = timestamp()
            try:
                response, rid = post("", payload, self.key, trace)
            finally:
                audit["generation_wall_s"] = monotonic() - clock
            stage = "receipt"
            raw = response.get("usage") or {}
            detail = raw.get("input_tokens_details") or {}
            audit["usage"] = {"input_tokens": raw.get("input_tokens"), "output_tokens": raw.get("output_tokens"),
                              "cached_input_tokens": detail.get("cached_tokens"),
                              "cache_write_input_tokens": detail.get("cache_write_tokens"),
                              "reasoning_output_tokens": (raw.get("output_tokens_details") or {}).get("reasoning_tokens")}
            audit.update(request_id=rid, response_id=response.get("id"), model_returned=response.get("model"),
                         service_tier=response.get("service_tier"), response_status=response.get("status"),
                         receipt={"type": "response", "usage": raw})
            cost = per_call(audit["usage"]) if response.get("service_tier") == "default" else None
            self.budget.settle(trace, cost, rid, response)
            audit["rate_card_usd"] = None if cost is None else str(cost)
            model = response.get("model") or ""
            if (not rid or not response.get("id") or not (model == MODEL or model.startswith(MODEL + "-"))
                    or cost is None or raw["input_tokens"] > tokens or raw["output_tokens"] > MAX_OUTPUT):
                raise ValueError("receipt_requires_review")
            if response.get("status") != "completed":
                audit["incomplete_details"] = response.get("incomplete_details")
                raise ValueError("model_" + str(response.get("status")))
            stage = "decode"
            content = [part for item in response["output"] if item["type"] == "message" for part in item["content"]]
            if any(part["type"] == "refusal" for part in content):
                raise ValueError("model_refusal")
            texts = [part["text"] for part in content if part["type"] == "output_text"]
            if len(texts) != 1:
                raise ValueError("invalid_action_format")
            audit["response"] = texts[0]
            action = json.loads(texts[0])
            if not isinstance(action, dict) or set(action) != set(self.schema["required"]):
                raise ValueError("invalid_action_format")
            audit["action"] = {name: val for name, val in action.items() if val is not None}
        except HTTPError as error:
            audit.update(failure=f"{stage}_http_{error.code}", transport_status_codes=[str(error.code)],
                         error_request_id=error.headers.get("x-request-id"))
            error.close()
        except (OSError, HTTPException, sqlite3.Error, json.JSONDecodeError, KeyError, TypeError) as error:
            audit["failure"] = stage + "_" + type(error).__name__
        except ValueError as error:
            audit["failure"] = str(error)
        audit.update(finished_utc=timestamp(), wall_s=monotonic()-started)
        return audit
