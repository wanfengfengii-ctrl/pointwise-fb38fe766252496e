import sqlite3
from dataclasses import asdict, dataclass
from typing import Iterable


@dataclass(frozen=True)
class ReviewItem:
    item_id: int
    receipt_id: int
    request_id: str
    diagram_id: str
    page_id: int
    card_id: str
    page_order: int
    signed_at: int
    conclusion: str | None

    def as_dict(self) -> dict:
        return {**asdict(self), 'status': 'pending' if self.conclusion is None else 'resolved'}


_ITEM_QUERY = '''
    SELECT v.item_id, v.receipt_id, q.request_id, q.diagram_id, q.page_id,
           v.card_id, v.page_order, r.signed_at, v.conclusion
    FROM review_items AS v
    JOIN receipts AS r ON r.receipt_id = v.receipt_id
    JOIN requests AS q ON q.request_id = r.request_id
'''


def insert_review_items(db: sqlite3.Connection, rows: Iterable[tuple[int, str, int]]) -> None:
    db.executemany(
        'INSERT INTO review_items(receipt_id, card_id, page_order) VALUES (?, ?, ?)', rows
    )


def get_review_item(db: sqlite3.Connection, item_id: int) -> ReviewItem | None:
    row = db.execute(_ITEM_QUERY + ' WHERE v.item_id = ?', (item_id,)).fetchone()
    return ReviewItem(**dict(row)) if row is not None else None


def list_review_items(
    db: sqlite3.Connection,
    *,
    diagram_id: str | None = None,
    request_id: str | None = None,
    start: int | None = None,
    end: int | None = None,
) -> list[ReviewItem]:
    conditions = []
    values = []
    for clause, value in (
        ('q.diagram_id = ?', diagram_id),
        ('q.request_id = ?', request_id),
        ('r.signed_at >= ?', start),
        ('r.signed_at < ?', end),
    ):
        if value is not None:
            conditions.append(clause)
            values.append(value)
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    query = _ITEM_QUERY + where + ' ORDER BY v.receipt_id, v.page_order'
    return [ReviewItem(**dict(row)) for row in db.execute(query, values)]
