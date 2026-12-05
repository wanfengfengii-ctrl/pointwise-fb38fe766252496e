import sqlite3


def append_edition(
    db: sqlite3.Connection, diagram_id: str, revision: int, previous_edition_id: int | None
) -> int:
    cursor = db.execute(
        'INSERT INTO editions(diagram_id, revision, previous_id) VALUES (?, ?, ?)',
        (diagram_id, revision, previous_edition_id),
    )
    return cursor.lastrowid


def read_current_edition(db: sqlite3.Connection, diagram_id: str) -> int | None:
    row = db.execute(
        'SELECT edition_id FROM editions WHERE diagram_id = ? ORDER BY edition_id DESC LIMIT 1',
        (diagram_id,),
    ).fetchone()
    return row['edition_id'] if row else None


def read_edition_history(db: sqlite3.Connection, diagram_id: str) -> list[dict]:
    rows = db.execute(
        '''SELECT e.edition_id, e.revision, e.previous_id, p.page_id, p.page_key, p.page_order
           FROM editions AS e JOIN edition_pages AS p ON p.edition_id = e.edition_id
           WHERE e.diagram_id = ? ORDER BY e.edition_id, p.page_order''',
        (diagram_id,),
    ).fetchall()
    errata_rows = db.execute(
        '''SELECT edition_id, adoption_id, approval_id, item_id, page_id, card_id
           FROM errata_editions WHERE diagram_id = ?''',
        (diagram_id,),
    ).fetchall()
    errata = {
        row['edition_id']: {
            'adoption_id': row['adoption_id'],
            'approval_id': row['approval_id'],
            'page_id': row['page_id'],
            'item_id': row['item_id'],
            'card_id': row['card_id'],
        }
        for row in errata_rows
    }
    editions: dict[int, dict] = {}
    for row in rows:
        edition_id = row['edition_id']
        if edition_id not in editions:
            editions[edition_id] = {
                'edition_id': edition_id,
                'revision': row['revision'],
                'previous_edition_id': row['previous_id'],
                'pages': [],
            }
            if edition_id in errata:
                editions[edition_id]['errata'] = errata[edition_id]
        editions[edition_id]['pages'].append({
            'page_id': row['page_id'], 'page_key': row['page_key'], 'page_order': row['page_order']
        })
    return list(editions.values())
