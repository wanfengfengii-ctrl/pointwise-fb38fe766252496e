import json
import sqlite3
from dataclasses import dataclass
from typing import Iterable

from app.layout.geometry import GridRect
from app.layout.placements import Placement


@dataclass(frozen=True)
class FormalCard:
    card_id: str
    text: str
    active: bool
    placement: Placement | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> 'FormalCard':
        placement = None
        if row['active']:
            placement = Placement(
                row['card_id'], row['page_key'], GridRect.parse(json.loads(row['rect'])), row['page_order']
            )
        return cls(row['card_id'], row['text'], bool(row['active']), placement)


def load_card_states(
    db: sqlite3.Connection, diagram_id: str, card_ids: Iterable[str] | None = None
) -> dict[str, FormalCard]:
    query = 'SELECT card_id, text, active, page_key, rect, page_order FROM formal_cards WHERE diagram_id = ?'
    if card_ids is None:
        return {row['card_id']: FormalCard.from_row(row) for row in db.execute(query, (diagram_id,))}

    ids = tuple(dict.fromkeys(card_ids))
    states = {}
    for start in range(0, len(ids), 500):
        batch = ids[start:start + 500]
        placeholders = ', '.join('?' for _ in batch)
        rows = db.execute(f'{query} AND card_id IN ({placeholders})', (diagram_id, *batch))
        states.update((row['card_id'], FormalCard.from_row(row)) for row in rows)
    return states


def apply_card_changes(db: sqlite3.Connection, diagram_id: str, cards: Iterable[FormalCard]) -> None:
    rows = []
    for card in cards:
        placement = card.placement
        rows.append((
            diagram_id,
            card.card_id,
            card.text,
            card.active,
            placement.page_key if placement else None,
            json.dumps(placement.rect.as_dict()) if placement else None,
            placement.page_order if placement else None,
        ))
    db.executemany(
        '''INSERT INTO formal_cards(diagram_id, card_id, text, active, page_key, rect, page_order)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(diagram_id, card_id) DO UPDATE SET
              text = excluded.text, active = excluded.active, page_key = excluded.page_key,
              rect = excluded.rect, page_order = excluded.page_order''',
        rows,
    )
