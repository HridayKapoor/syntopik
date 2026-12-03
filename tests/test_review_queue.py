"""Review Queue: the one answer to "what should I review right now?" (GLOSSARY.md, ADR-0001)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from syntopik.review_queue import build_queue  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def prop(pid: str, **kw):
    base = {"id": pid, "title": pid.upper(), "status": "solid", "nextReview": "2026-12-01", "statement": f"{pid} holds"}
    base.update(kw)
    return base


def due_ids(queue) -> list[str]:
    return [it["id"] for it in queue.due]


class TestReviewQueue(unittest.TestCase):
    def test_a_proposition_past_its_date_is_due_and_one_in_the_future_is_not(self) -> None:
        q = build_queue([prop("a"), prop("b", nextReview="2026-12-04")], now=NOW)
        self.assertEqual(due_ids(q), ["a"])

    def test_misconception_and_shaky_are_due_whatever_their_date(self) -> None:
        q = build_queue(
            [prop("s", status="shaky", nextReview="2027-01-01"), prop("m", status="Misconception", nextReview="2027-01-01")],
            now=NOW,
        )
        self.assertEqual(due_ids(q), ["m", "s"])

    def test_archived_and_suspended_propositions_are_never_due(self) -> None:
        q = build_queue(
            [prop("a"), prop("arch", archived=True), prop("susp", suspended=True), prop("weak", status="shaky", suspended=True)],
            now=NOW,
        )
        self.assertEqual(due_ids(q), ["a"])

    def test_include_archived_brings_archived_back_but_not_suspended(self) -> None:
        q = build_queue([prop("arch", archived=True), prop("susp", suspended=True)], now=NOW, include_archived=True)
        self.assertEqual(due_ids(q), ["arch"])

    def test_a_next_review_written_with_a_time_is_due_on_its_date(self) -> None:
        q = build_queue([prop("t", nextReview="2026-12-03T23:00:00Z"), prop("later", nextReview="2026-12-04T00:30:00Z")], now=NOW)
        self.assertEqual(due_ids(q), ["t"])

    def test_order_is_misconception_then_shaky_then_lowest_recall(self) -> None:
        strong = {"stability": 100.0, "last_review": "2026-12-01T12:00:00+00:00", "difficulty": 5.0}
        weak = {"stability": 0.5, "last_review": "2026-11-20T12:00:00+00:00", "difficulty": 5.0}
        q = build_queue(
            [
                prop("strong", fsrs=strong),
                prop("weak", fsrs=weak),
                prop("shaky", status="shaky"),
                prop("miscon", status="misconception"),
            ],
            now=NOW,
            compress=False,
        )
        self.assertEqual(due_ids(q), ["miscon", "shaky", "weak", "strong"])

    def test_a_proposition_reviewed_in_the_last_day_rests_until_tomorrow(self) -> None:
        revlog = [
            {"propId": "a", "ts": "2026-12-03T08:00:00+00:00", "rating": 3},
            {"propId": "b", "ts": "2026-12-01T08:00:00+00:00", "rating": 3},
        ]
        q = build_queue([prop("a"), prop("b")], revlog, now=NOW)
        self.assertEqual(due_ids(q), ["b"])
        self.assertEqual([it["id"] for it in q.resting], ["a"])

    def test_resting_reads_review_times_saved_under_older_field_names(self) -> None:
        revlog = [{"propId": "a", "reviewedAt": "2026-12-03T08:00:00+00:00"}, {"propId": "b", "date": "2026-12-03T09:00:00Z"}]
        q = build_queue([prop("a"), prop("b"), prop("c")], revlog, now=NOW)
        self.assertEqual(due_ids(q), ["c"])

    def test_a_review_logged_after_the_queue_time_does_not_make_it_rest(self) -> None:
        revlog = [{"propId": "a", "ts": "2026-12-03T18:00:00+00:00"}]
        q = build_queue([prop("a")], revlog, now=NOW)
        self.assertEqual(due_ids(q), ["a"])

    def test_occlusion_cards_do_not_rest(self) -> None:
        occ = prop("img", cues=[{"kind": "occlusion", "mask": "m1"}])
        revlog = [{"propId": "img", "ts": "2026-12-03T08:00:00+00:00", "cueKind": "occlusion"}]
        q = build_queue([occ], revlog, now=NOW)
        self.assertEqual(due_ids(q), ["img"])

    def test_resting_can_be_switched_off(self) -> None:
        revlog = [{"propId": "a", "ts": "2026-12-03T08:00:00+00:00"}]
        q = build_queue([prop("a")], revlog, now=NOW, rest=False)
        self.assertEqual(due_ids(q), ["a"])

    def test_a_composite_knocks_out_the_prerequisites_it_exercises(self) -> None:
        props = [prop("a", status="shaky"), prop("b", status="shaky"), prop("c", status="shaky")]
        chains = [{"from": "a", "to": "c", "relation": "implies"}, {"from": "b", "to": "c", "relation": "implies"}]
        q = build_queue(props, chains=chains, now=NOW)
        self.assertEqual(due_ids(q), ["c"])
        self.assertEqual(sorted(it["id"] for it in q.knocked_out), ["a", "b"])
        self.assertEqual(q.due_before_knockouts, 3)

    def test_knock_outs_can_be_switched_off(self) -> None:
        props = [prop("a", status="shaky"), prop("b", status="shaky"), prop("c", status="shaky")]
        chains = [{"from": "a", "to": "c", "relation": "implies"}, {"from": "b", "to": "c", "relation": "implies"}]
        q = build_queue(props, chains=chains, now=NOW, compress=False)
        self.assertEqual(len(q.due), 3)
        self.assertEqual(q.knocked_out, [])

    def test_new_propositions_are_live_never_reviewed_and_have_something_to_ask(self) -> None:
        props = [
            prop("n1", nextReview=None, status="planned"),
            prop("n2", nextReview="", status="planned"),
            prop("empty", nextReview=None, status="planned", statement=None),
            prop("paused", nextReview=None, status="planned", suspended=True),
            prop("gone", nextReview=None, status="planned", archived=True),
            prop("seen"),
        ]
        q = build_queue(props, now=NOW)
        self.assertEqual([p["id"] for p in q.new], ["n1", "n2"])
        self.assertEqual(due_ids(q), ["seen"])

    def test_propositions_without_an_id_are_ignored(self) -> None:
        q = build_queue([prop(""), {"status": "shaky"}, "not a dict", prop("a")], now=NOW)  # type: ignore[list-item]
        self.assertEqual(due_ids(q), ["a"])


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class TestEverySurfaceAgrees(unittest.TestCase):
    """One workspace, every surface that shows a due count: they must all give the same number."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.ws = Path(cls._tmp.name)
        cls.env = {**os.environ, "SYNT_WORKSPACE": str(cls.ws), "PYTHONPATH": str(ROOT)}
        subprocess.run([sys.executable, "-B", "-m", "syntopik", "init"], cwd=cls.ws, env=cls.env,
                       capture_output=True, text=True, timeout=60, check=True)
        now = datetime.now(timezone.utc)
        today = now.date()
        yesterday = (today - timedelta(days=1)).isoformat()
        kg = cls.ws / "knowledge-graph"
        _write_jsonl(kg / "propositions.jsonl", [
            prop("past", nextReview=yesterday),
            prop("later-today", nextReview=f"{today.isoformat()}T23:59:00Z"),
            prop("paused", status="shaky", suspended=True),
            prop("wrapped-up", nextReview=yesterday, archived=True),
            prop("just-reviewed", nextReview=yesterday),
            prop("future", nextReview=(today + timedelta(days=5)).isoformat()),
        ])
        _write_jsonl(kg / "revlog.jsonl", [
            {"propId": "just-reviewed", "ts": (now - timedelta(minutes=5)).isoformat(), "rating": 3},
        ])
        _write_jsonl(kg / "chains.jsonl", [])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", "-m", "syntopik", *args], cwd=self.ws, env=self.env,
                              capture_output=True, text=True, timeout=120, check=False)

    def test_review_shows_live_due_propositions_that_are_not_resting(self) -> None:
        proc = self.run_cli("review", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["dueCount"], 2)
        self.assertEqual(sorted(it["id"] for it in data["items"]), ["later-today", "past"])


if __name__ == "__main__":
    unittest.main()
