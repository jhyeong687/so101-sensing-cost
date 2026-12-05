"""Offline regression fixtures for the registered-study report. No provider client is invoked."""
from dataclasses import asdict
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from direct_astra import Budget
from run_registered_astra import episode_key, registration
from summarize_astra_study import RATE_LONG, RATE_SHORT
from summarize_registered_astra import report


class RegisteredSummaryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "registered"
        self.plan = registration()
        self.cards = {"short": RATE_SHORT, "long": RATE_LONG}

    def test_no_run_directory(self):
        s = report(self.root)
        self.assertFalse(self.root.exists())
        self.assertEqual(s["all"]["by_status"]["not_started"], 48)
        self.assertIsNone(s["all"]["known_estimate_usd"])
        self.assertIsNone(s["all"]["success_rate_scored"])
        self.assertEqual(s["E_minus_C"]["pairs"], [])

    def prepare(self):
        self.root.mkdir()
        (self.root / "manifest.json").write_text(json.dumps(dict(backend="direct_responses", plan=self.plan, rate_card=self.cards)))
        self.budget = Budget(self.root / "usage.sqlite3", Decimal(10), 10)
        self.addCleanup(self.budget.db.close)

    def slot(self, index, outcome, priced=True, reserve=True):
        row = self.plan[index]
        name = row["seed"] + "-" + row["arm"]
        path = self.root / row["task"] / name
        path.mkdir(parents=True)
        trace = "local-" + name
        attempt = dict(index=1, submitted_utc="2026-12-05T01:00:00+00:00")
        (path / "attempts.jsonl").write_text(json.dumps(attempt) + "\n")
        turn = dict(**attempt, finished_utc="2026-12-05T01:00:02+00:00", backend="direct_responses", client_request_id=trace,
                    local_s=.2, wall_s=2, encoding_s=.1, input_count_s=.2)
        if reserve:
            self.budget.reserve(trace, name, 1, 1000)
            turn.update(generation_submitted_utc=attempt["submitted_utc"], generation_wall_s=1.7)
            if priced:
                raw = dict(input_tokens=1000, output_tokens=100, input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                           output_tokens_details=dict(reasoning_tokens=18))
                self.budget.settle(trace, Decimal(".012"), trace + "-request", dict(id=trace + "-response", usage=raw))
                turn.update(request_id=trace + "-request", response_id=trace + "-response")
        if outcome:
            (path / "turns.jsonl").write_text(json.dumps(turn) + "\n")
            (path / "result.json").write_text(json.dumps(dict(key=asdict(episode_key(row)), condition=row["arm"],
                                                              outcome=outcome, calls=1, reason="fixture", simulation_s=.5)))

    def test_partial_failures_and_incomplete_reservations(self):
        self.prepare()
        # Slots 1/2/3 form one matched scene A/E/C.
        self.slot(0, "infrastructure_error", priced=False, reserve=False)
        self.slot(1, "success")
        self.slot(2, "failed")
        self.slot(3, None, priced=False)
        # A remote failure after dispatch, with no returned usage.
        self.slot(4, "infrastructure_error", priced=False)
        s = report(self.root)
        a = s["all"]
        self.assertEqual(a["by_status"], dict(not_started=43, in_progress_or_interrupted=1, infrastructure_error=2, success=1, failed=1, timeout=0))
        self.assertEqual(a["success_rate_scored"], .5)
        self.assertIsNone(a["final_success_fraction_all_assigned"])
        self.assertEqual(a["reserved_generations"], 4)
        self.assertEqual(a["unresolved_reservations"], 2)
        self.assertEqual(a["known_estimate_usd"], "0.024")
        self.assertGreater(Decimal(a["unresolved_reserved_usd"]), Decimal(0))
        self.assertEqual(a["usage_known_subtotal"]["input"], 2000)
        self.assertEqual(a["usage_known_subtotal"]["output"], 200)
        self.assertEqual(a["usage_known_subtotal"]["reasoning_output"], 36)
        self.assertIsNone(s["provider_billed_usd"])
        self.assertEqual(s["E_minus_A"]["pairs"], [])
        self.assertEqual(s["E_minus_C"]["robot_scored_pairs"], 1)
        self.assertEqual(s["E_minus_C"]["pairs"][0]["success_difference"], 1)
        self.assertEqual(Decimal(s["E_minus_C"]["pairs"][0]["rate_card_usd_difference"]), 0)
        self.assertEqual(s["episodes"][1]["observed_response_span_s"], 2)
        self.assertIsNone(s["episodes"][3]["episode_estimate_usd"])

    def test_corrupt_or_mismatched_evidence(self):
        self.prepare()
        self.slot(1, "success")
        self.budget.db.execute("UPDATE calls SET estimated_nano=estimated_nano+1")
        with self.assertRaisesRegex(ValueError, "does not reproduce"):
            report(self.root)
        (self.root / "manifest.json").unlink()
        with self.assertRaisesRegex(ValueError, "without a direct study manifest"):
            report(self.root)

    def test_timeout_is_scored(self):
        self.prepare()
        self.slot(1, "timeout")
        self.slot(2, "failed")
        s = report(self.root)
        self.assertEqual(s["all"]["success_rate_scored"], 0)
        self.assertEqual(s["E_minus_C"]["robot_scored_pairs"], 1)


if __name__ == "__main__":
    unittest.main()
