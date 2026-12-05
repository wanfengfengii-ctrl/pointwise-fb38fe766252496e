import sqlite3
from dataclasses import dataclass

from app.edition.pages import FrozenPage, PrintedCard, read_frozen_page
from app.intake.database import invalid
from app.layout.geometry import GridRect


@dataclass(frozen=True)
class PrintedSelection:
    page: FrozenPage
    members: tuple[PrintedCard, ...]


def select_printed_cards(
    db: sqlite3.Connection, diagram_id: str, page_id: int, rect: GridRect
) -> PrintedSelection:
    page = read_frozen_page(db, page_id)
    if page.diagram_id != diagram_id:
        raise invalid('issued page belongs to a different diagram', 'page_diagram_mismatch')
    members = tuple(card for card in page.cards if rect.overlap_area(card.rect) > 0)
    return PrintedSelection(page, members)
