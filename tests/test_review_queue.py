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
        # Hooks change output format inside a host agent; scrub its markers like tests/_helpers.py does.
        host_vars = ("CLAUDECODE", "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CODEX_HOME")
        cls.env = {k: v for k, v in os.environ.items() if k not in host_vars}
        cls.env.update({"SYNT_WORKSPACE": str(cls.ws), "PYTHONPATH": str(ROOT)})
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
            prop("step-1", status="shaky"),
            prop("step-2", status="shaky"),
            prop("whole-proof", status="shaky"),
            prop("brand-new", nextReview=None, status="planned"),
            prop("paused-new", nextReview=None, status="planned", suspended=True),
            prop("caps-status", status="Shaky", nextReview=(today + timedelta(days=9)).isoformat()),
            prop("blank-date", nextReview="  ", status="solid"),
            {"status": "shaky", "title": "row without an id"},
        ])
        _write_jsonl(kg / "revlog.jsonl", [
            {"propId": "just-reviewed", "ts": (now - timedelta(minutes=5)).isoformat(), "rating": 3},
        ])
        subprocess.run([sys.executable, "-B", "-m", "syntopik", "profile", "calibrate", "--json"], cwd=cls.ws,
                       env=cls.env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, check=True)
        _write_jsonl(kg / "chains.jsonl", [
            {"from": "step-1", "to": "whole-proof", "relation": "implies"},
            {"from": "step-2", "to": "whole-proof", "relation": "implies"},
        ])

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
        self.assertEqual(data["dueCount"], 4)
        self.assertEqual(sorted(it["id"] for it in data["items"]), ["caps-status", "later-today", "past", "whole-proof"])
        self.assertEqual(data["knockedOutCount"], 2)

    def test_report_due_now_is_the_review_count_and_names_the_knock_outs(self) -> None:
        proc = self.run_cli("report", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        due = json.loads(proc.stdout)["due"]
        self.assertEqual(due["now"], 4)
        self.assertEqual(due["knockedOut"], 2)
        text = self.run_cli("report").stdout
        self.assertIn("4 now", text)
        self.assertIn("2 covered by harder ideas", text)

    def test_next_move_points_at_the_first_card_review_will_show(self) -> None:
        from syntopik.brainstem import plan_next_move

        res = plan_next_move(self.ws)
        self.assertTrue(res.get("ok"), res)
        blob = json.dumps(res)
        self.assertIn("whole-proof", blob)
        self.assertIn("knocks out 2 prereqs", blob)

    def test_mcp_frontier_gives_the_review_count_and_the_knocked_out_ids(self) -> None:
        from syntopik.mcp_http import _handle_get_frontier

        res = _handle_get_frontier(self.ws, {})
        data = res.get("structuredContent") or json.loads(res["content"][0]["text"])
        self.assertEqual(data["dueCount"], 4)
        self.assertEqual(sorted(data["knockedOutIds"]), ["step-1", "step-2"])
        self.assertEqual(sorted(it["id"] for it in data["dueItems"]), ["caps-status", "later-today", "past", "whole-proof"])

    def test_catch_up_plan_leaves_paused_and_wrapped_up_ideas_alone(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "srs_engine.py"), "recover", "--kg-dir",
             str(self.ws / "knowledge-graph"), "--no-sync"],
            capture_output=True, text=True, timeout=120, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        blob = proc.stdout
        self.assertNotIn("wrapped-up", blob)
        self.assertNotIn("paused", blob)
        self.assertIn("step-1", blob)

    def test_web_dashboard_counts_the_same_due_propositions(self) -> None:
        from syntopik.server import _build_python_fallback_state

        kg = self.ws / "knowledge-graph"
        _state, hub = _build_python_fallback_state(self.ws, kg, self.ws / "chapters")
        ids = sorted(it["id"] for it in hub["dueItems"])
        # The dashboard lists every Due proposition (before resting and knock-outs), never paused or wrapped-up ones.
        self.assertEqual(ids, ["caps-status", "just-reviewed", "later-today", "past", "step-1", "step-2", "whole-proof"])
        self.assertEqual(ids, self.python_due_ids())

    def test_the_new_concepts_hint_counts_only_what_review_will_introduce(self) -> None:
        from syntopik.cli import _nothing_due_lines

        lines = "\n".join(_nothing_due_lines(self.ws / "knowledge-graph", datetime.now(timezone.utc).date().isoformat()))
        self.assertIn("2 concept(s) not started yet", lines)  # brand-new, blank-date

    def python_due_ids(self) -> list[str]:
        from syntopik.review_queue import is_due
        from syntopik.storage import load_jsonl

        today = datetime.now(timezone.utc).date().isoformat()
        return sorted(p["id"] for p in load_jsonl(self.ws / "knowledge-graph" / "propositions.jsonl") if is_due(p, today))

    def run_node(self, script: str) -> dict:
        import shutil

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, env=self.env,
                              capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_studio_frontier_matches_review(self) -> None:
        src = (ROOT / "mcp-app" / "mlh-studio" / "src" / "workspace.mjs").as_uri()
        data = self.run_node(
            f"import {{ getFrontier }} from {json.dumps(src)};"
            f"const r = getFrontier({json.dumps(str(self.ws))});"
            "console.log(JSON.stringify({dueCount: r.dueCount, knockedOutIds: r.knockedOutIds,"
            " ids: (r.dueItems || []).map((d) => d.id)}));"
        )
        self.assertEqual(data["dueCount"], 4)
        self.assertEqual(sorted(data["knockedOutIds"]), ["step-1", "step-2"])
        self.assertEqual(sorted(data["ids"]), ["caps-status", "later-today", "past", "whole-proof"])

    def test_studio_node_rule_agrees_with_the_python_rule(self) -> None:
        from syntopik.review_queue import is_due
        from syntopik.storage import load_jsonl

        today = datetime.now(timezone.utc).date().isoformat()
        props = load_jsonl(self.ws / "knowledge-graph" / "propositions.jsonl")
        src = (ROOT / "mcp-app" / "mlh-studio" / "src" / "workspace.mjs").as_uri()
        data = self.run_node(
            f"import {{ isDueProposition }} from {json.dumps(src)};"
            f"const props = {json.dumps(props)};"
            f"console.log(JSON.stringify(props.filter((p) => isDueProposition(p, {json.dumps(today)})).map((p) => p.id)));"
        )
        self.assertEqual(sorted(data), sorted(p["id"] for p in props if is_due(p, today)))

    def test_offline_dashboard_lists_the_same_due_propositions_as_the_web_dashboard(self) -> None:
        kg = self.ws / "knowledge-graph"
        out = self.ws / "graph-data-test.js"
        self.run_node_script(ROOT / "scripts" / "sync-graph.mjs", "--kg-dir", str(kg),
                             "--chapters-dir", str(self.ws / "chapters"), "--out", str(out))
        hub = self.run_node(
            f"import {{ createRequire }} from 'node:module'; globalThis.window = {{}};"
            f"createRequire(import.meta.url)({json.dumps(str(out))});"
            "console.log(JSON.stringify(window.__STUDY_HUB__));"
        )
        self.assertEqual(sorted(it["id"] for it in hub["dueItems"]), self.python_due_ids())

    def test_session_greeting_never_mentions_paused_or_wrapped_up_ideas(self) -> None:
        proc = self.run_node_script(ROOT / ".agents" / "hooks" / "session-start.mjs",
                                    env_extra={"MLH_KG_DIR": str(self.ws / "knowledge-graph")}, stdin="{}")
        msg = json.loads(proc.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        import re

        mentioned = set(re.findall(r"([a-z][a-z0-9-]+) \((?:shaky|misconception|due [0-9-]+)\)", msg))
        self.assertEqual(sorted(mentioned), self.python_due_ids())

    def test_dashboard_pages_count_due_ideas_with_the_same_rule(self) -> None:
        props = [p for p in self.fixture_props() if isinstance(p, dict) and p.get("id")]
        for page in ("dashboard.html", "knowledge-graph/viewer.html"):
            html = (ROOT / page).read_text(encoding="utf-8")
            funcs = []
            for name in ("getNextReview", "parseDateUtcDays", "getTodayIso", "getCountdown", "isNodeDue"):
                start = html.index(f"  function {name}(")
                funcs.append(html[start:html.index("\n  }\n", start) + 4])
            ids = self.run_node(
                "\n".join(funcs)
                + f"\nconst props = {json.dumps(props)};"
                + "console.log(JSON.stringify(props.filter(isNodeDue).map((p) => p.id)));"
            )
            self.assertEqual(sorted(ids), self.python_due_ids(), page)

    def fixture_props(self) -> list:
        from syntopik.storage import load_jsonl

        return load_jsonl(self.ws / "knowledge-graph" / "propositions.jsonl")

    def run_node_script(self, script: Path, *args: str, env_extra: dict | None = None,
                        stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        import shutil

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        proc = subprocess.run([node, str(script), *args], cwd=self.ws, env={**self.env, **(env_extra or {})},
                              input=stdin, capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc


# Every place allowed to spell out the due rule itself (ADR-0001). Anything else must ask
# syntopik/review_queue.py (Python) or one of the listed Node mirrors.
DUE_RULE_HOMES = {
    "syntopik/review_queue.py": "the rule",
    "syntopik/pocket.py": "standalone fallback of the same rule",
    "syntopik/fsrs_core.py": "recover/forecast: callers pass live_props()",
    "syntopik/forks.py": "Blunder Forks have their own schedule",
    "syntopik/mcp_http.py": "Blunder Forks have their own schedule",
    "scripts/sync-graph.mjs": "Node mirror (runs without Python)",
    ".agents/hooks/session-start.mjs": "Node mirror (runs without Python)",
    "mcp-app/mlh-studio/src/workspace.mjs": "Node mirror (isDueProposition) and fork schedule",
}
DUE_RULE_SIGNATURE = (
    r"\b(?:nextReview|next_review|due_date|due_str|nxt|nr|next)\b[^\n]{0,40}<=\s*(?:today|today_str|today_iso|today_s)\b"
)


class TestTheDueRuleLivesInOnePlace(unittest.TestCase):
    def test_no_new_copies_of_the_due_rule(self) -> None:
        import re

        pattern = re.compile(DUE_RULE_SIGNATURE)
        roots = ["syntopik", "scripts", ".agents/hooks", "mcp-app/mlh-studio/src"]
        found: set[str] = set()
        for root in roots:
            for path in sorted((ROOT / root).rglob("*")):
                if path.suffix not in (".py", ".mjs", ".js") or "node_modules" in path.parts:
                    continue
                if pattern.search(path.read_text(encoding="utf-8", errors="replace")):
                    found.add(path.relative_to(ROOT).as_posix())
        extra = sorted(found - set(DUE_RULE_HOMES))
        self.assertEqual(
            extra,
            [],
            "These files compare a next-review date with today themselves. Use syntopik/review_queue.py "
            "(is_due / build_queue) instead, or add the file to DUE_RULE_HOMES with the reason.",
        )


if __name__ == "__main__":
    unittest.main()
