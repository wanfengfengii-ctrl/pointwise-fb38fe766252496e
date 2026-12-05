import json
import sqlite3

from app.handover.reconcile import reconcile_shift
from app.handover.shifts import load_shift_scope


def seal_handover(db: sqlite3.Connection, shift_id: str) -> dict:
    scope = load_shift_scope(db, shift_id)
    snapshot = {**scope.as_dict(), **reconcile_shift(db, scope)}
    cursor = db.execute(
        'INSERT INTO handovers(shift_id, snapshot) VALUES (?, ?)',
        (shift_id, json.dumps(snapshot, ensure_ascii=False)),
    )
    return {'handover_id': cursor.lastrowid, **snapshot}
