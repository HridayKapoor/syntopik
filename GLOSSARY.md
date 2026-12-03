# Syntopik

Syntopik helps one learner understand a subject deeply and keep it: ideas go into a knowledge graph, and a spaced-repetition schedule decides what to review and when.

## Ideas and their state

**Proposition**:
One self-contained idea in the learner's knowledge graph, with its own review schedule. The learner sees it as a **Card**.
_Avoid_: node, concept, item, fact

**Card**:
How a **Proposition** is shown during review: a prompt (cue) the learner answers and then rates.
_Avoid_: flashcard, note

**Status**:
How well the learner currently holds a **Proposition**: `planned`, `misconception`, `shaky` or `solid`.
_Avoid_: level, grade

**Sunset**:
Wrapping up a finished chapter: its leaf **Propositions** are **Archived** and its core ones kept at a lighter target. Can be undone.
_Avoid_: prune, retire

**Archived**:
A **Proposition** taken out of reviews by a **Sunset**.
_Avoid_: deleted, hidden

**Suspended**:
A **Proposition** the learner (or an imported deck) has paused; it is kept but never scheduled.
_Avoid_: disabled, frozen

**Live**:
A **Proposition** that is neither **Archived** nor **Suspended**. Only live propositions are ever **Due** or **New**.

## The review queue

**Review Queue**:
The one answer to "what should I review right now?", shared by every place that shows a due count: review, the progress report, the next-move advice, the Studio and the dashboard.
_Avoid_: due list, review list, backlog

**Due**:
A **Live** **Proposition** whose **Status** is `misconception` or `shaky`, or whose next review date is today or earlier.
_Avoid_: overdue (reserve for due before today), pending

**Resting**:
A **Due** **Proposition** reviewed in the last 24 hours. It is left out of the **Review Queue** until tomorrow so the learner is not quizzed twice in a row.
_Avoid_: buried, snoozed

**Knocked Out**:
A **Due** **Proposition** left out of the **Review Queue** because reviewing a harder idea that builds on it already exercises it (FIRe credit).
_Avoid_: skipped, compressed

**New**:
A **Live** **Proposition** that has never been reviewed and has something to ask. Review introduces a few at a time.
_Avoid_: unstarted, fresh
