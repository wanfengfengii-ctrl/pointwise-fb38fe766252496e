from dataclasses import dataclass
from typing import Iterable

from app.intake.database import identifier, integer, invalid, object_value
from app.layout.geometry import GridRect


@dataclass(frozen=True)
class Placement:
    card_id: str
    page_key: str
    rect: GridRect
    page_order: int

    def as_dict(self) -> dict:
        return {
            'card_id': self.card_id,
            'rect': self.rect.as_dict(),
            'page_order': self.page_order,
        }


@dataclass(frozen=True)
class DraftPage:
    page_key: str
    width: int
    height: int
    cards: tuple[Placement, ...]


def parse_placements(raw_pages: object) -> tuple[DraftPage, ...]:
    if not isinstance(raw_pages, list) or not raw_pages:
        raise invalid('pages must be a nonempty ordered array', 'invalid_layout')
    pages = []
    page_keys = set()
    card_ids = set()
    for raw_page in raw_pages:
        page = object_value(raw_page, 'page')
        page_key = identifier(page.get('page_key'), 'page_key')
        if page_key in page_keys:
            raise invalid(f'duplicate page {page_key}', 'invalid_layout')
        page_keys.add(page_key)
        width = integer(page.get('width'), 'width', 1)
        height = integer(page.get('height'), 'height', 1)
        raw_cards = page.get('cards')
        if not isinstance(raw_cards, list):
            raise invalid('cards must be an ordered array', 'invalid_layout')
        cards = []
        for position, raw_card in enumerate(raw_cards, 1):
            card = object_value(raw_card, 'placement')
            card_id = identifier(card.get('card_id'), 'card_id')
            if card_id in card_ids:
                raise invalid(f'duplicate placement of {card_id}', 'invalid_layout')
            rect = GridRect.parse(card.get('rect'))
            if not rect.within_page(width, height):
                raise invalid(f'placement of {card_id} extends outside {page_key}', 'invalid_layout')
            card_ids.add(card_id)
            cards.append(Placement(card_id, page_key, rect, position))
        pages.append(DraftPage(page_key, width, height, tuple(cards)))
    return tuple(pages)


def index_placements(pages: Iterable[DraftPage]) -> dict[str, Placement]:
    return {card.card_id: card for page in pages for card in page.cards}
