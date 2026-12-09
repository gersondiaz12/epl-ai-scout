"""The operator review queue for unmatched records (the console's Identity page).

Reads the open queue (app.identity.resolve.open_records) and turns an
operator's choice into decisions through app.identity.resolve.decide, the same
path as the CLI: decisions are append-only manual overrides that the matcher
only reads, applied at once. Only the record id, a candidate key from that
record's own candidate list, and a reason come from the request; the ids
written are read from the stored record.
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.identity.resolve import decide, open_records
from app.models import MatchRun, Player, PlayerMatchDecision, UnmatchedRecord

ACTIONS = ("link", "reject_candidates", "out_of_scope")
REASON_MAX = 500


class ReviewError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def sources(session: Session) -> list[tuple[str, int]]:
    """Every source the matcher has run for, with its open record count."""
    names = session.scalars(select(MatchRun.source).distinct().order_by(MatchRun.source)).all()
    return [(s, len(open_records(session, s))) for s in names]


def queue(session: Session, source: str | None, limit: int) -> tuple[list[UnmatchedRecord], int]:
    """Open records, newest first (by the run that first queued them)."""
    names = [source] if source else [s for s, _ in sources(session)]
    rows = [r for s in names for r in open_records(session, s)]
    rows.sort(key=lambda r: (r.first_seen_run_id, r.id), reverse=True)
    return rows[:limit], len(rows)


def run_times(session: Session, records: list[UnmatchedRecord]) -> dict[int, object]:
    ids = {r.first_seen_run_id for r in records} | {r.last_seen_run_id for r in records}
    if not ids:
        return {}
    rows = session.execute(select(MatchRun.id, MatchRun.started_at).where(MatchRun.id.in_(ids)))
    return {run_id: started for run_id, started in rows}


def _subject(side: str, external_id, player_id):
    """What identifies a record (or a decision about it) on the record's side:
    the external id for a source record, the player id for one of ours."""
    return ("ext", external_id) if side == "source_record" else ("player", player_id)


def decisions_for(session: Session, records: list[UnmatchedRecord]) -> dict[int, list]:
    """Active decisions about each record, newest first."""
    out: dict[int, list] = {r.id: [] for r in records}
    by_record: dict[tuple, list[int]] = {}  # (source, subject) -> record ids
    for r in records:
        if (r.external_id if r.side == "source_record" else r.player_id) is not None:
            key = (r.source, _subject(r.side, r.external_id, r.player_id))
            by_record.setdefault(key, []).append(r.id)
    if not by_record:
        return out
    srcs = {src for src, _ in by_record}
    rows = session.scalars(
        select(PlayerMatchDecision)
        .where(PlayerMatchDecision.superseded_by.is_(None), PlayerMatchDecision.source.in_(srcs))
        .order_by(PlayerMatchDecision.id.desc())
    ).all()
    for d in rows:
        for kind in (("ext", d.external_id), ("player", d.player_id)):
            for rid in by_record.get((d.source, kind), []):
                out[rid].append(d)
    return out


def recent_decisions(session: Session, source: str | None, limit: int) -> list[PlayerMatchDecision]:
    """Every decision, newest first, including superseded ones (the history)."""
    q = select(PlayerMatchDecision).order_by(PlayerMatchDecision.id.desc()).limit(limit)
    if source:
        q = q.where(PlayerMatchDecision.source == source)
    return list(session.scalars(q))


def withdrawn_by(session: Session, note_ids: list[int]) -> dict[int, int]:
    """For each withdrawal note, the decision it withdrew (resolve.undo)."""
    if not note_ids:
        return {}
    rows = session.execute(
        select(PlayerMatchDecision.superseded_by, PlayerMatchDecision.id).where(
            PlayerMatchDecision.superseded_by.in_(note_ids),
            PlayerMatchDecision.id.not_in(note_ids),
        )
    )
    return {note: decision for note, decision in rows}


def player_names(session: Session, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    rows = session.execute(select(Player.id, Player.name).where(Player.id.in_(ids)))
    return {pid: name for pid, name in rows}


def _is_open(session: Session, record: UnmatchedRecord) -> bool:
    latest = session.scalar(
        select(func.max(MatchRun.id)).where(
            MatchRun.source == record.source, MatchRun.dataset == record.dataset
        )
    )
    return record.last_seen_run_id == latest


@dataclass(frozen=True)
class Pair:
    external_id: str
    player_id: int


def _pair(record: UnmatchedRecord, candidate_key: str) -> Pair:
    """The (external id, player id) a candidate of this record stands for."""
    if record.side == "source_record":
        try:
            return Pair(record.external_id, int(candidate_key))
        except (TypeError, ValueError):
            raise ReviewError(422, "That candidate isn't a player.") from None
    return Pair(candidate_key, record.player_id)


def resolve(
    session: Session,
    *,
    record_id: int,
    action: str,
    reason: str,
    by: str,
    candidate_key: str | None = None,
) -> list[PlayerMatchDecision]:
    """Record the operator's decision(s) for one open record. Raises
    ReviewError; the caller commits (all of an action's decisions or none)."""
    reason = reason.strip()
    if not reason or len(reason) > REASON_MAX:
        raise ReviewError(422, f"Give a reason of 1 to {REASON_MAX} characters.")
    if action not in ACTIONS:
        raise ReviewError(422, "Unknown action.")
    record = session.get(UnmatchedRecord, record_id)
    if record is None:
        raise ReviewError(404, "Record not found.")
    if not _is_open(session, record):
        raise ReviewError(409, "This record isn't open any more: the matcher has run since.")
    keys = [str(c.get("key")) for c in record.candidates if c.get("key") is not None]
    common = {"source": record.source, "reason": reason, "by": by}

    try:
        if action == "link":
            if candidate_key is None or candidate_key not in keys:
                raise ReviewError(422, "Choose one of this record's candidates.")
            p = _pair(record, candidate_key)
            return [
                decide(
                    session,
                    decision="link",
                    external_id=p.external_id,
                    player_id=p.player_id,
                    **common,
                )
            ]
        if action == "reject_candidates":
            if not keys:
                raise ReviewError(422, "This record has no candidates to reject.")
            out = []
            for k in dict.fromkeys(keys):  # unique, in order
                p = _pair(record, k)
                out.append(
                    decide(
                        session,
                        decision="reject",
                        external_id=p.external_id,
                        player_id=p.player_id,
                        **common,
                    )
                )
            return out
        # out_of_scope: this record has no counterpart; stop queueing it.
        if record.side == "source_record":
            if record.external_id is None:
                raise ReviewError(422, "This record has no source id.")
            return [decide(session, decision="no_match", external_id=record.external_id, **common)]
        return [decide(session, decision="no_match", player_id=record.player_id, **common)]
    except ValueError as e:  # decide(): no such player, blank reason
        raise ReviewError(422, str(e)) from None
