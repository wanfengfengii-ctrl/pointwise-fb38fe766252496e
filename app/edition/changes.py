from dataclasses import dataclass, replace

from app.edition.cards import FormalCard
from app.intake.database import identifier, invalid, object_value, text_value
from app.layout.geometry import GridRect
from app.layout.moves import CardMove, plan_card_moves
from app.layout.placements import DraftPage, index_placements


@dataclass(frozen=True)
class EditionChangePlan:
    updates: tuple[FormalCard, ...]
    printed_texts: dict[str, str]


def _change_error(message: str):
    return invalid(message, 'invalid_change')


def _group_changes(raw_changes: object) -> dict[str, dict[str, dict]]:
    if not isinstance(raw_changes, list):
        raise _change_error('changes must be an array')
    grouped: dict[str, dict[str, dict]] = {}
    for raw in raw_changes:
        change = object_value(raw, 'change')
        card_id = identifier(change.get('card_id'), 'card_id')
        operation = change.get('op')
        if operation not in ('add', 'edit', 'move', 'withdraw'):
            raise _change_error(f'unsupported operation for {card_id}')
        operations = grouped.setdefault(card_id, {})
        if operation in operations:
            raise _change_error(f'repeated {operation} for {card_id}')
        operations[operation] = change
    return grouped


def _check_move(card_id: str, proposed: dict, actual: CardMove | None) -> None:
    target_page = identifier(proposed.get('page_key'), 'page_key')
    target_rect = GridRect.parse(proposed.get('rect'))
    if actual is None or (actual.target.page_key, actual.target.rect) != (target_page, target_rect):
        raise _change_error(f'move of {card_id} does not match the draft target')


def plan_edition_changes(
    current: dict[str, FormalCard], pages: tuple[DraftPage, ...], raw_changes: object
) -> EditionChangePlan:
    targets = index_placements(pages)
    previous = {card_id: card.placement for card_id, card in current.items() if card.placement is not None}
    moves = {move.card_id: move for move in plan_card_moves(previous, targets)}
    states = dict(current)
    for card_id, operations in _group_changes(raw_changes).items():
        card = current.get(card_id)
        if 'add' in operations:
            if card is not None or len(operations) != 1:
                raise _change_error(f'cannot add existing or simultaneously changed card {card_id}')
            text = text_value(operations['add'].get('text'), 'text')
            states[card_id] = FormalCard(card_id, text, True, targets.get(card_id))
            continue
        if card is None or not card.active:
            raise _change_error(f'{card_id} is not an active formal card')
        if 'withdraw' in operations:
            if len(operations) != 1:
                raise _change_error(f'withdrawal of {card_id} cannot be combined with another change')
            states[card_id] = replace(card, active=False, placement=None)
            continue
        if 'move' in operations:
            _check_move(card_id, operations['move'], moves.get(card_id))
        if 'edit' in operations:
            text = text_value(operations['edit'].get('text'), 'text')
            states[card_id] = replace(card, text=text)

    active_ids = {card_id for card_id, card in states.items() if card.active}
    omitted = sorted(active_ids - targets.keys())
    unexpected = sorted(targets.keys() - active_ids)
    if omitted or unexpected:
        raise _change_error(f'active cards and draft differ: missing {omitted}, unexpected {unexpected}')

    for card_id, placement in targets.items():
        states[card_id] = replace(states[card_id], placement=placement)
    updates = tuple(card for card_id, card in states.items() if card != current.get(card_id))
    return EditionChangePlan(updates, {card_id: states[card_id].text for card_id in targets})
