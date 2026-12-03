#!/usr/bin/env python3
"""A learner's ledgers never lose a line: a byte-order mark, a stray bad byte or a broken line
must not crash a command, and a rewrite must never silently drop what it could not read.

See `syntopik/storage.py` (load_jsonl, save_jsonl_atomic, load_json) and
`docs/adr/0002-ledgers-never-lose-a-line.md`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from syntopik.storage import load_json, load_jsonl, save_json_atomic, save_jsonl_atomic  # noqa: E402

BOM = b"\xef\xbb\xbf"


def _quarantined_bytes(kg: Path) -> bytes:
    qdir = kg / ".quarantine"
    if not qdir.is_dir():
        return b""
    return b"".join(p.read_bytes() for p in sorted(qdir.iterdir()))


class TestLoading(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="synt-ledger-safety-")
        self.kg = Path(self._tmp.name) / "knowledge-graph"
        self.kg.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_byte_order_mark_does_not_hide_the_first_row(self) -> None:
        path = self.kg / "propositions.jsonl"
        path.write_bytes(BOM + b'{"id": "first"}\n{"id": "second"}\n')
        self.assertEqual([r["id"] for r in load_jsonl(path)], ["first", "second"])

    def test_a_bad_byte_spoils_only_its_own_line(self) -> None:
        path = self.kg / "revlog.jsonl"
        path.write_bytes(b'{"id": "a"}\n{"id": "b", "note": "caf\xe9"}\n\xff\xfe{broken\n{"id": "c"}\n')
        ids = [r["id"] for r in load_jsonl(path)]
        self.assertEqual(ids, ["a", "b", "c"])

    def test_windows_line_endings_load(self) -> None:
        path = self.kg / "chains.jsonl"
        path.write_bytes(b'{"id": "a"}\r\n{"id": "b"}\r\n')
        self.assertEqual([r["id"] for r in load_jsonl(path)], ["a", "b"])

    def test_a_line_separator_inside_a_title_does_not_split_the_row(self) -> None:
        path = self.kg / "propositions.jsonl"
        save_jsonl_atomic(path, [{"id": "a", "title": "one\u2028two"}, {"id": "b"}])
        self.assertEqual([r["id"] for r in load_jsonl(path)], ["a", "b"])

    def test_a_json_file_with_a_byte_order_mark_still_loads(self) -> None:
        path = self.kg / "learner-profile.json"
        path.write_bytes(BOM + json.dumps({"name": "kept"}).encode("utf-8"))
        self.assertEqual(load_json(path, default={}), {"name": "kept"})


class TestRewriting(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="synt-ledger-safety-")
        self.kg = Path(self._tmp.name) / "knowledge-graph"
        self.kg.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_rewrite_keeps_unreadable_lines_aside_byte_for_byte(self) -> None:
        path = self.kg / "propositions.jsonl"
        truncated = b'{"id": "c", "title": "crash mid-app'
        not_an_object = b"[1, 2]"
        bad_bytes = b'{"id": "d", \xff\xfe}'
        path.write_bytes(b'{"id": "a"}\n' + truncated + b"\n" + not_an_object + b"\n" + bad_bytes + b"\n")

        rows = load_jsonl(path)
        rows.append({"id": "b"})
        save_jsonl_atomic(path, rows)

        self.assertEqual([r["id"] for r in load_jsonl(path)], ["a", "b"])
        kept = _quarantined_bytes(self.kg)
        for line in (truncated, not_an_object, bad_bytes):
            self.assertIn(line, kept)

    def test_a_clean_rewrite_sets_nothing_aside(self) -> None:
        path = self.kg / "propositions.jsonl"
        path.write_bytes(BOM + b'{"id": "a"}\r\n\r\n{"id": "b"}\n')
        save_jsonl_atomic(path, load_jsonl(path))
        self.assertEqual(_quarantined_bytes(self.kg), b"")
        self.assertEqual(path.read_bytes(), b'{"id": "a"}\n{"id": "b"}\n')

    def test_rewriting_twice_does_not_set_the_same_line_aside_twice(self) -> None:
        path = self.kg / "propositions.jsonl"
        path.write_bytes(b'{"id": "a"}\n{broken\n')
        save_jsonl_atomic(path, load_jsonl(path))
        save_jsonl_atomic(path, load_jsonl(path))
        self.assertEqual(_quarantined_bytes(self.kg).count(b"{broken"), 1)

    def test_a_place_to_set_lines_aside_that_cannot_be_written_does_not_block_the_rewrite(self) -> None:
        path = self.kg / "propositions.jsonl"
        path.write_bytes(b'{"id": "a"}\n{broken\n')
        (self.kg / ".quarantine").write_text("a file where the folder should be", encoding="utf-8")
        save_jsonl_atomic(path, load_jsonl(path) + [{"id": "b"}])
        self.assertEqual([r["id"] for r in load_jsonl(path)], ["a", "b"])
        self.assertIn(b"{broken", path.read_bytes())

    def test_a_json_file_that_could_not_be_read_is_kept_before_it_is_replaced(self) -> None:
        path = self.kg / "learner-profile.json"
        path.write_bytes(b'{"name": "half a fi')
        self.assertEqual(load_json(path, default={}), {})
        save_json_atomic(path, {"name": "new"})
        self.assertEqual(load_json(path), {"name": "new"})
        self.assertIn(b'{"name": "half a fi', _quarantined_bytes(self.kg))


class TestHealthCheck(unittest.TestCase):
    def test_the_health_check_reads_a_byte_order_mark_the_same_way(self) -> None:
        from syntopik.ledger_check import repair_ledgers, scan_ledgers

        with tempfile.TemporaryDirectory(prefix="synt-ledger-safety-") as tmp:
            kg = Path(tmp)
            (kg / "propositions.jsonl").write_bytes(BOM + b'{"id": "first"}\n{"id": "second"}\n')
            self.assertEqual(scan_ledgers(kg)["corruptLines"], 0)
            repair_ledgers(kg)
            self.assertEqual([r["id"] for r in load_jsonl(kg / "propositions.jsonl")], ["first", "second"])
            self.assertEqual(_quarantined_bytes(kg), b"")


class TestStudyCommands(unittest.TestCase):
    """End to end: the commands a learner runs survive a ledger saved by Windows Notepad."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="synt-ledger-safety-")
        self.kg = Path(self._tmp.name) / "knowledge-graph"
        self.kg.mkdir()
        (self.kg / "propositions.jsonl").write_bytes(
            BOM
            + b'{"id": "first", "title": "First idea", "status": "shaky", "nextReview": "2026-01-01"}\n'
            + b'{"id": "second", "title": "Second idea", "status": "shaky", "nextReview": "2026-01-01"}\n'
            + b'{"id": "broken", "title": "half a li\n'
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _srs(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "srs_engine.py"), *args, "--kg-dir", str(self.kg)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(ROOT),
            timeout=120,
        )

    def test_rating_a_card_keeps_every_other_card(self) -> None:
        done = self._srs("review", "second", "--rating", "good", "--no-sync")
        self.assertEqual(done.returncode, 0, done.stderr)
        ids = [r["id"] for r in load_jsonl(self.kg / "propositions.jsonl")]
        self.assertEqual(ids, ["first", "second"])
        self.assertIn(b'half a li', _quarantined_bytes(self.kg))


class TestPocketTimestamps(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="synt-ledger-safety-")
        self.kg = Path(self._tmp.name) / "knowledge-graph"
        self.kg.mkdir()
        (self.kg / "propositions.jsonl").write_text(
            json.dumps({"id": "p", "title": "P", "status": "shaky", "nextReview": "2026-01-01"}) + "\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_phone_review_with_an_unreadable_time_is_not_recorded_as_now(self) -> None:
        from syntopik.pocket import import_pocket_sync

        payload = {
            "reviews": [
                {"reviewId": "r1", "propId": "p", "rating": "good", "reviewedAt": "yesterday at 9"},
                {"reviewId": "r2", "propId": "p", "rating": "good", "ts": "2026-12-01T08:00:00Z"},
            ]
        }
        out = import_pocket_sync(self._tmp.name, payload, kg_dir=self.kg, no_sync=True)
        self.assertEqual(out["importedCount"], 1)
        self.assertEqual(out["unreadableTimeReviewIds"], ["r1"])
        self.assertEqual([r["ts"] for r in load_jsonl(self.kg / "revlog.jsonl")], ["2026-12-01T08:00:00Z"])


if __name__ == "__main__":
    unittest.main()
