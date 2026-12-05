import json
import sqlite3
from dataclasses import dataclass

from app.intake.database import ServiceError, identifier, integer, invalid, missing


@dataclass(frozen=True)
class ShiftScope:
    shift_id: str
    diagram_ids: frozenset[str]
    start: int
    end: int

    def includes(self, diagram_id: str, signed_at: int) -> bool:
        return diagram_id in self.diagram_ids and self.start <= signed_at < self.end

    def as_dict(self) -> dict:
        return {
            'shift_id': self.shift_id,
            'diagram_ids': sorted(self.diagram_ids),
            'start': self.start,
            'end': self.end,
        }


def _find_shift(db: sqlite3.Connection, shift_id: str) -> ShiftScope | None:
    row = db.execute(
        'SELECT diagram_ids, starts_at, ends_at FROM shifts WHERE shift_id = ?', (shift_id,)
    ).fetchone()
    if row is None:
        return None
    return ShiftScope(shift_id, frozenset(json.loads(row['diagram_ids'])), row['starts_at'], row['ends_at'])


def load_shift_scope(db: sqlite3.Connection, shift_id: str) -> ShiftScope:
    scope = _find_shift(db, shift_id)
    if scope is None:
        raise missing('shift_not_found', 'unknown shift')
    return scope


def register_shift(db: sqlite3.Connection, body: dict) -> ShiftScope:
    shift_id = identifier(body.get('shift_id'), 'shift_id')
    raw_diagrams = body.get('diagram_ids')
    if not isinstance(raw_diagrams, list) or not raw_diagrams:
        raise invalid('diagram_ids must be a nonempty array')
    diagrams = frozenset(identifier(value, 'diagram_id') for value in raw_diagrams)
    start = integer(body.get('start'), 'start')
    end = integer(body.get('end'), 'end')
    if start >= end:
        raise invalid('shift start must be earlier than shift end')
    scope = ShiftScope(shift_id, diagrams, start, end)
    previous = _find_shift(db, shift_id)
    if previous is not None:
        if previous != scope:
            raise ServiceError(409, 'shift_conflict', 'shift already has a different scope')
        return previous
    db.execute(
        'INSERT INTO shifts(shift_id, diagram_ids, starts_at, ends_at) VALUES (?, ?, ?, ?)',
        (shift_id, json.dumps(sorted(diagrams), ensure_ascii=False), start, end),
    )
    return scope
