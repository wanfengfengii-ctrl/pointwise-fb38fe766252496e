from dataclasses import dataclass
from typing import Mapping

from app.layout.placements import Placement


@dataclass(frozen=True)
class CardMove:
    card_id: str
    source: Placement
    target: Placement

    def as_dict(self) -> dict:
        return {
            'card_id': self.card_id,
            'from': {'page_key': self.source.page_key, **self.source.as_dict()},
            'to': {'page_key': self.target.page_key, **self.target.as_dict()},
        }


def plan_card_moves(
    previous: Mapping[str, Placement], candidate: Mapping[str, Placement]
) -> tuple[CardMove, ...]:
    moves = []
    for card_id, target in candidate.items():
        source = previous.get(card_id)
        if source is None:
            continue
        if (source.page_key, source.rect) != (target.page_key, target.rect):
            moves.append(CardMove(card_id, source, target))
    return tuple(moves)
