# Ledgers never lose a line: unreadable lines are set aside before a rewrite

`storage.load_jsonl` skips lines it cannot read so one bad line never stops a study session. But most commands load a ledger, change some rows and write the whole file back with `save_jsonl_atomic`, so every skipped line was deleted on the next save. A file saved by Windows Notepad (a byte-order mark makes the first line unreadable), one stray non-UTF-8 byte (which crashed the command outright), or a line cut short by a crash mid-append was enough to lose a card or a review for good.

We decided:

- One line rule, `storage.classify_jsonl_line`: a line is readable only when it is valid UTF-8 and one JSON object. `load_jsonl` reads bytes, drops a leading byte-order mark, splits only on `\n`, `\r\n` and `\r` (a U+2028 inside a title no longer splits a row) and skips any other line, so a bad byte spoils only its own line instead of crashing the command.
- `save_jsonl_atomic` re-reads the file under the same lock and appends every unreadable line, byte for byte, to `.quarantine/<file>.<timestamp>.jsonl` next to it before replacing the file; if that folder cannot be made, to a hidden `.<file>.<timestamp>.jsonl.unreadable` beside it; if neither can be written, the lines stay at the end of the file.
- `save_json_atomic` keeps a copy of a JSON file `load_json` could not read the same way before replacing it, and `load_json` accepts a byte-order mark.
- `ledger_check` (`syntopik doctor`) uses the same rule, so the health check and the loader agree on what is broken.
- The Studio app (`mcp-app/mlh-studio/src/workspace.mjs`: `readJsonl`, `writeJsonlAtomic`) mirrors the rule and the setting aside, because it rewrites `propositions.jsonl` and `chains.jsonl` without Python. Rebuild `dist/` after editing.
- The standalone fallback loaders (used only when the `syntopik` package cannot be imported) accept a byte-order mark and otherwise keep their old behaviour.

`tests/test_ledger_safety.py` holds the cases.

Known gap: callers load rows before taking the lock that `save_jsonl_atomic` holds, so a valid line appended by another process in between is still overwritten. Closing it needs a load-modify-save helper under one lock.

## Considered Options

- **Refuse to rewrite a file that has unreadable lines.** Rejected: rating a card would fail until the learner ran `doctor --fix`, which they cannot do mid-session.
- **Keep unreadable lines in the file forever.** Rejected as the default: the file stays broken and every save carries the bad lines along. Kept only as the fallback when `.quarantine/` cannot be written.
- **Set lines aside when loading.** Rejected: loading happens in read-only places (plugin caches, dashboards) and far more often than saving; setting aside at save time is the one moment the line would otherwise be lost.
