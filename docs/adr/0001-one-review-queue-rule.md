# One Review Queue rule, owned by Python, mirrored in Node under a contract test

Every surface that shows a due count (review, report, next move, Studio, dashboard, session-start hook) used to re-derive "what is due" itself, and the copies drifted: some counted Archived or Suspended propositions, some compared full timestamps, some ignored Resting ones. We decided the rule lives in one Python module (`syntopik/review_queue.py`), and every Python surface asks it. The Node scripts (`sync-graph.mjs`, `session-start.mjs`, the Studio's fallback in `workspace.mjs`) must run on machines without Python, so each keeps a small inline Node copy of the Live + Due rule (inline, because these files get copied on their own into wheels and plugin caches), and `tests/test_review_queue.py` feeds one ledger fixture to every surface and fails if any disagrees. `syntopik/pocket.py` imports the Python rule but keeps a same-rule fallback because it is also run as a standalone file.

## Considered Options

- **Node reads a queue snapshot written by Python.** Rejected: the PostToolUse hook runs after an agent edits a ledger directly, before any Python has run, so the snapshot would be stale exactly when the dashboard refreshes.
- **Node shells out to Python.** Rejected: hooks must work in plugin caches and on Windows with Node alone.
