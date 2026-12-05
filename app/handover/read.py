import json
import sqlite3

from app.intake.database import missing


def read_handover(db: sqlite3.Connection, handover_id: int) -> dict:
    row = db.execute('SELECT snapshot FROM handovers WHERE handover_id = ?', (handover_id,)).fetchone()
    if row is None:
        raise missing('handover_not_found', 'unknown handover')
    return {'handover_id': handover_id, **json.loads(row['snapshot'])}
