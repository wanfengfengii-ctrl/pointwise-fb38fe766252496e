import json
import sqlite3
from dataclasses import dataclass
from typing import Mapping

from app.intake.database import missing
from app.layout.geometry import GridRect
from app.layout.placements import DraftPage


@dataclass(frozen=True)
class PrintedCard:
    card_id: str
    text: str
    rect: GridRect
    page_order: int

    def as_dict(self) -> dict:
        return {
            'card_id': self.card_id,
            'text': self.text,
            'rect': self.rect.as_dict(),
            'page_order': self.page_order,
        }


@dataclass(frozen=True)
class FrozenPage:
    page_id: int
    edition_id: int
    diagram_id: str
    page_key: str
    page_order: int
    width: int
    height: int
    cards: tuple[PrintedCard, ...]

    def as_dict(self) -> dict:
        return {
            'page_id': self.page_id,
            'edition_id': self.edition_id,
            'diagram_id': self.diagram_id,
            'page_key': self.page_key,
            'page_order': self.page_order,
            'width': self.width,
            'height': self.height,
            'cards': [card.as_dict() for card in self.cards],
        }


def write_frozen_page(
    db: sqlite3.Connection,
    edition_id: int,
    page_order: int,
    draft_page: DraftPage,
    printed_texts: Mapping[str, str],
) -> dict:
    contents = {
        'width': draft_page.width,
        'height': draft_page.height,
        'cards': [
            {**placement.as_dict(), 'text': printed_texts[placement.card_id]}
            for placement in draft_page.cards
        ],
    }
    cursor = db.execute(
        'INSERT INTO edition_pages(edition_id, page_key, page_order, printed) VALUES (?, ?, ?, ?)',
        (edition_id, draft_page.page_key, page_order, json.dumps(contents, ensure_ascii=False)),
    )
    return {'page_id': cursor.lastrowid, 'page_key': draft_page.page_key, 'page_order': page_order}


def read_frozen_page(db: sqlite3.Connection, page_id: int) -> FrozenPage:
    row = db.execute(
        '''SELECT p.*, e.diagram_id FROM edition_pages AS p
           JOIN editions AS e ON e.edition_id = p.edition_id WHERE p.page_id = ?''',
        (page_id,),
    ).fetchone()
    if row is None:
        raise missing('page_not_found', 'unknown issued page')
    contents = json.loads(row['printed'])
    cards = tuple(
        PrintedCard(card['card_id'], card['text'], GridRect.parse(card['rect']), card['page_order'])
        for card in contents['cards']
    )
    return FrozenPage(
        page_id, row['edition_id'], row['diagram_id'], row['page_key'], row['page_order'],
        contents['width'], contents['height'], cards,
    )
