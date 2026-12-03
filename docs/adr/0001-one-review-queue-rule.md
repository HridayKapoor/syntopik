# One Review Queue rule, owned by Python, mirrored in Node under a contract test

Every surface that shows a due count (review, report, next move, Studio, dashboard, session-start hook) used to re-derive "what is due" itself, and the copies drifted: some counted Archived or Suspended propositions, some compared full timestamps, some ignored Resting ones. We decided the rule lives in one Python module (`syntopik/review_queue.py`), and every Python surface asks it. The Node hooks (`sync-graph.mjs`, `session-start.mjs`) must run on machines without Python, so they keep a small Node copy of the rule, and a contract test feeds the same ledger fixture to both and fails if their counts differ.

## Considered Options

- **Node reads a queue snapshot written by Python.** Rejected: the PostToolUse hook runs after an agent edits a ledger directly, before any Python has run, so the snapshot would be stale exactly when the dashboard refreshes.
- **Node shells out to Python.** Rejected: hooks must work in plugin caches and on Windows with Node alone.
