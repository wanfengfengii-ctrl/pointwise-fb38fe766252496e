import sqlite3
from collections.abc import Callable

from app.edition.cards import load_card_states
from app.edition.history import read_current_edition
from app.intake.database import ServiceError, integer
from app.intake.receipts import ReceiptMember, read_receipt, store_receipt
from app.intake.requests import (
    SubmissionParameters,
    find_request,
    register_request,
    same_request_parameters,
)
from app.intake.selection import select_printed_cards
from app.review.assign import assign_review_items


def submit_comment(
    db: sqlite3.Connection, body: dict, clock: Callable[[], int]
) -> tuple[int, dict]:
    parameters = SubmissionParameters.parse(body)
    earlier = find_request(db, parameters.request_id)
    if earlier is not None:
        if not same_request_parameters(earlier, parameters):
            raise ServiceError(409, 'request_conflict', 'request number already has different parameters')
        receipt = read_receipt(db, parameters.request_id)
        if receipt is not None:
            return 200, {'receipt': receipt.as_dict()}

    selection = select_printed_cards(db, parameters.diagram_id, parameters.page_id, parameters.rect)
    if earlier is None:
        register_request(db, parameters)
    if not selection.members:
        return 422, {'error': 'no_selection', 'message': 'no printed card has positive-area overlap'}

    card_ids = tuple(card.card_id for card in selection.members)
    states = load_card_states(db, parameters.diagram_id, card_ids)
    if any(card_id not in states or not states[card_id].active for card_id in card_ids):
        return 409, {'error': 'reselect', 'message': 'at least one original card is no longer active'}

    confirmed_edition = read_current_edition(db, parameters.diagram_id)
    if confirmed_edition is None:
        raise RuntimeError('an issued page has no confirmed edition')
    signed_at = integer(clock(), 'signed_at')
    members = tuple(ReceiptMember(card.card_id, card.page_order, card.text) for card in selection.members)
    receipt = store_receipt(db, parameters, confirmed_edition, signed_at, members)
    assign_review_items(db, receipt)
    return 201, {'receipt': receipt.as_dict()}
