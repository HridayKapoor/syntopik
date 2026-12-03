"""Review Queue: the one answer to "what should I review right now?".

Every surface that shows a due count (review, report, next move, Studio, dashboards) asks this
module instead of re-deriving the rule, so they can never disagree. See `GLOSSARY.md` for the
terms (Live, Due, Resting, Knocked Out, New) and `docs/adr/0001-one-review-queue-rule.md`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from syntopik.fsrs_core import (
    _parse_utc_dt,
    apply_sibling_burying,
    card_retrievability,
    compress_due_queue,
    load_fsrs_parameters,
)
from syntopik.storage import load_jsonl

WEAK_STATUSES = ("misconception", "shaky")
_STATUS_RANK = {"misconception": 0, "shaky": 1}


@dataclass
class ReviewQueue:
    """What to review now. `due` is ordered and already excludes Resting and Knocked Out ones."""

    today: str
    due: list[dict[str, Any]] = field(default_factory=list)
    resting: list[dict[str, Any]] = field(default_factory=list)
    knocked_out: list[dict[str, Any]] = field(default_factory=list)
    due_before_knockouts: int = 0
    new: list[dict[str, Any]] = field(default_factory=list)
    compression_summary: str = ""
    savings_pct: float = 0.0

    @property
    def knocked_out_ids(self) -> list[str]:
        return [str(it.get("id")) for it in self.knocked_out]


def is_live(prop: Any, *, include_archived: bool = False) -> bool:
    """A Proposition that can be scheduled: has an id, is not Suspended, and (unless asked) not Archived."""
    if not isinstance(prop, dict) or not str(prop.get("id") or "").strip():
        return False
    if prop.get("suspended"):
        return False
    return include_archived or not prop.get("archived")


def live_props(props: Iterable[Any]) -> list[dict[str, Any]]:
    """Only the Live propositions (for callers that schedule or count, like recover and forecast)."""
    return [p for p in props if is_live(p)]


def status_of(prop: dict[str, Any]) -> str:
    return str(prop.get("status") or "planned").strip().lower()


def review_date(prop: dict[str, Any]) -> str | None:
    """The date part of `nextReview` (`YYYY-MM-DD`), or None when the proposition was never scheduled."""
    raw = prop.get("nextReview")
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()[:10]


def _is_scheduled_now(prop: dict[str, Any], today: str) -> bool:
    if status_of(prop) in WEAK_STATUSES:
        return True
    d = review_date(prop)
    return d is not None and d <= today


def is_due(prop: Any, today: str, *, include_archived: bool = False) -> bool:
    """Due = Live and (weak status, or next review date is today or earlier). Ignores Resting/Knock-outs."""
    return is_live(prop, include_archived=include_archived) and _is_scheduled_now(prop, today)


def _cue_kind(prop: dict[str, Any]) -> str:
    cues = [c for c in (prop.get("cues") or []) if isinstance(c, dict)]
    has_occ = bool(prop.get("occlusion")) or any(c.get("occlusion") or c.get("kind") == "occlusion" for c in cues)
    only_occ = not any(c.get("kind", "recall") != "occlusion" for c in cues)
    return "occlusion" if has_occ and only_occ else "recall"


def _has_something_to_ask(prop: dict[str, Any]) -> bool:
    return bool(prop.get("cues") or prop.get("statement") or prop.get("prompt"))


def _review_time(row: dict[str, Any]) -> datetime | None:
    for key in ("ts", "reviewedAt", "date"):
        ts = _parse_utc_dt(row.get(key))
        if ts is not None:
            return ts
    return None


def _past_reviews(revlog: Iterable[Any], now: datetime) -> list[dict[str, Any]]:
    """Review rows at or before `now`, each with a normalised `ts` so resting reads every field name."""
    out: list[dict[str, Any]] = []
    for row in revlog:
        if not isinstance(row, dict):
            continue
        ts = _review_time(row)
        if ts is None or ts > now:
            continue
        out.append({**row, "ts": ts.isoformat()})
    return out


def _item(prop: dict[str, Any], now: datetime, params: Sequence[float] | None) -> dict[str, Any]:
    retr: float | None = None
    if isinstance(prop.get("fsrs"), dict):
        try:
            retr = round(float(card_retrievability(prop["fsrs"], now, parameters=params)), 3)
        except Exception:
            retr = None
    return {
        "id": str(prop["id"]).strip(),
        "subject": prop.get("subject"),
        "chapter": prop.get("chapter"),
        "title": prop.get("title"),
        "status": status_of(prop),
        "bktMastery": prop.get("bktMastery"),
        "nextReview": prop.get("nextReview"),
        "retrievability": retr,
        "cueKind": _cue_kind(prop),
        "notes": prop.get("notes", ""),
    }


def build_queue(
    props: Iterable[Any],
    revlog: Iterable[Any] = (),
    chains: Sequence[dict[str, Any]] = (),
    *,
    now: datetime | None = None,
    parameters: Sequence[float] | None = None,
    rest: bool = True,
    compress: bool = True,
    include_archived: bool = False,
) -> ReviewQueue:
    """Build the Review Queue from ledger rows at `now` (UTC; defaults to the current time)."""
    ref = _parse_utc_dt(now) if now is not None else datetime.now(timezone.utc)
    if ref is None:
        raise ValueError(f"build_queue: cannot read the time {now!r}")
    today = ref.date().isoformat()

    due: list[dict[str, Any]] = []
    new: list[dict[str, Any]] = []
    for p in props:
        if not is_live(p, include_archived=include_archived):
            continue
        if _is_scheduled_now(p, today):
            due.append(_item(p, ref, parameters))
        elif review_date(p) is None and is_live(p) and _has_something_to_ask(p):
            new.append(p)

    due.sort(
        key=lambda it: (
            _STATUS_RANK.get(it["status"], 2),
            it["retrievability"] if it["retrievability"] is not None else 0.5,
            it["id"],
        )
    )

    resting: list[dict[str, Any]] = []
    if rest:
        due, resting = apply_sibling_burying(due, _past_reviews(revlog, ref), now=ref)

    queue = ReviewQueue(today=today, due=due, resting=resting, due_before_knockouts=len(due), new=new)
    if compress:
        comp = compress_due_queue(due, list(chains))
        queue.due = list(comp["selected"])
        queue.knocked_out = list(comp["knockedOut"])
        queue.compression_summary = str(comp.get("summary") or "")
        queue.savings_pct = float(comp.get("savingsPct") or 0.0)
    return queue


def load_queue(kg_dir: Path | str, *, now: datetime | None = None, **options: Any) -> ReviewQueue:
    """`build_queue` over the ledgers in a knowledge-graph folder (propositions, revlog, chains, FSRS params)."""
    kg = Path(kg_dir)
    return build_queue(
        load_jsonl(kg / "propositions.jsonl"),
        load_jsonl(kg / "revlog.jsonl"),
        load_jsonl(kg / "chains.jsonl"),
        now=now,
        parameters=load_fsrs_parameters(kg),
        **options,
    )
