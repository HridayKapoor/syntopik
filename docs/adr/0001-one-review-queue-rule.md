# One Review Queue rule, owned by Python, mirrored in Node under shared-fixture tests

Every surface that shows a due count (review, report, next move, Studio, dashboards, session-start hook) used to re-derive "what is due" itself, and the copies drifted: some counted Archived or Suspended propositions, some compared full timestamps, some ignored Resting ones. We decided the rule lives in one Python module, `syntopik/review_queue.py`, and every Python surface asks it.

Code that must run without Python keeps a small mirror of the Live + Due rule, inline because each of these files is also copied on its own into wheels, plugin caches or the static demo site:

- `scripts/sync-graph.mjs` (`isDueProposition`): offline dashboard data.
- `.agents/hooks/session-start.mjs`: the AI tutor's greeting.
- `mcp-app/mlh-studio/src/workspace.mjs` (`isDueProposition`, `restingPropositionIds`): Studio fallbacks and flashcard deck; rebuild `dist/` after editing.
- `dashboard.html` and `knowledge-graph/viewer.html` (`isNodeDue`): the pages compute due in the browser; rebuild `docs/` with `scripts/build_demo_site.py`.
- `syntopik/pocket.py`: imports the Python rule, with a same-rule fallback for standalone runs.

FIRe knock-outs exist only in Python. `tests/test_review_queue.py` feeds one ledger fixture to every surface and mirror and fails if any disagrees; it also fails if a new file starts comparing a review date with today itself.

## Considered Options

- **Node reads a queue snapshot written by Python.** Rejected: the PostToolUse hook runs after an agent edits a ledger directly, before any Python has run, so the snapshot would be stale exactly when the dashboard refreshes.
- **Node shells out to Python for the exact queue.** Tried and dropped: the hook has an 8s budget, and under pipx/uv the `python3` on PATH often cannot import `syntopik`, so it silently fell back anyway.
