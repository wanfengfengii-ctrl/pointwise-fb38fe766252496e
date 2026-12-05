import sqlite3

from app.errata.peer import PeerUnavailable, peer_json
from app.intake.database import (
    ServiceError, identifier, integer, missing, text_value,
)


def approval_as_dict(row: sqlite3.Row) -> dict:
    return {
        'approval_id': row['approval_id'],
        'item_id': row['item_id'],
        'page_id': row['page_id'],
        'base_edition_id': row['base_edition_id'],
        'replacement_text': row['replacement_text'],
        'diagram_id': row['diagram_id'],
        'card_id': row['card_id'],
        'status': row['status'],
    }


def _find_approval(db: sqlite3.Connection, approval_id: str) -> sqlite3.Row | None:
    return db.execute(
        'SELECT * FROM errata_approvals WHERE approval_id = ?', (approval_id,)
    ).fetchone()


def read_approval(db: sqlite3.Connection, approval_id: str) -> dict:
    approval_id = identifier(approval_id, 'approval_id')
    row = _find_approval(db, approval_id)
    if row is None:
        raise missing('approval_not_found', 'unknown errata approval')
    return approval_as_dict(row)


def _peer_get(peer, path):
    try:
        return peer_json(peer, 'GET', path)
    except PeerUnavailable as error:
        raise ServiceError(503, 'peer_unavailable', str(error)) from None


def _require_peer_status(status, reply, expected=200):
    if status == expected:
        return reply
    if status == 404:
        raise missing(reply.get('error', 'peer_reference_not_found'),
                      reply.get('message', 'peer reference not found'))
    raise ServiceError(503, 'peer_error', 'peer desk did not confirm the reference')


class _ApprovalInputs:
    def __init__(self, body: dict):
        self.approval_id = identifier(body.get('approval_id'), 'approval_id')
        self.item_id = integer(body.get('item_id'), 'item_id', 1)
        self.page_id = integer(body.get('page_id'), 'page_id', 1)
        self.base_edition_id = integer(body.get('base_edition_id'), 'base_edition_id', 1)
        self.replacement_text = text_value(body.get('replacement_text'), 'replacement_text')

    def same_as(self, row: sqlite3.Row) -> bool:
        return (
            row['item_id'], row['page_id'], row['base_edition_id'], row['replacement_text']
        ) == (self.item_id, self.page_id, self.base_edition_id, self.replacement_text)


def _scope_error(message: str, code: str = 'approval_scope_mismatch') -> ServiceError:
    return ServiceError(409, code, message)


def _verify_against_publisher(peer, inputs: _ApprovalInputs) -> tuple[str, str]:
    reviews = _require_peer_status(*_peer_get(peer, '/reviews'))
    items = reviews.get('items')
    if not isinstance(items, list):
        raise ServiceError(503, 'peer_error', 'peer review queue is not readable')
    item = next((entry for entry in items
                 if isinstance(entry, dict) and entry.get('item_id') == inputs.item_id), None)
    if item is None:
        raise missing('review_not_found', 'unknown review item')
    if item.get('conclusion') is None:
        raise _scope_error('the review item has not been resolved', 'review_pending')
    diagram_id = item.get('diagram_id')
    card_id = item.get('card_id')
    if not isinstance(diagram_id, str) or not isinstance(card_id, str):
        raise ServiceError(503, 'peer_error', 'peer review item is incomplete')
    if item.get('page_id') != inputs.page_id:
        raise _scope_error('page is not the original page of that review item', 'page_scope_mismatch')

    page = _require_peer_status(*_peer_get(peer, f'/pages/{inputs.page_id}'))
    if page.get('diagram_id') != diagram_id:
        raise _scope_error('original page belongs to a different diagram', 'page_diagram_mismatch')
    named = [card for card in page.get('cards', [])
             if isinstance(card, dict) and card.get('card_id') == card_id
             and card.get('page_order') == item.get('page_order')]
    if not named:
        raise _scope_error('card is not the named card on the original page', 'card_scope_mismatch')

    history = _require_peer_status(*_peer_get(peer, f'/editions/{diagram_id}'))
    editions = history.get('editions')
    if not isinstance(editions, list) or not editions:
        raise missing('edition_not_found', 'unknown formal edition')
    edition_ids = [entry.get('edition_id') for entry in editions if isinstance(entry, dict)]
    if inputs.base_edition_id not in edition_ids:
        raise missing('edition_not_found', 'unknown formal edition')
    return diagram_id, card_id


def create_approval(db: sqlite3.Connection, body: dict, peer) -> tuple[int, dict]:
    inputs = _ApprovalInputs(body)
    existing = _find_approval(db, inputs.approval_id)
    if existing is not None:
        if inputs.same_as(existing):
            return 200, approval_as_dict(existing)
        raise ServiceError(409, 'approval_conflict',
                           'approval number already has different parameters')
    diagram_id, card_id = _verify_against_publisher(peer, inputs)
    db.execute(
        '''INSERT INTO errata_approvals(
               approval_id, item_id, page_id, base_edition_id, replacement_text,
               diagram_id, card_id, status, adoption_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'approved', NULL)''',
        (inputs.approval_id, inputs.item_id, inputs.page_id, inputs.base_edition_id,
         inputs.replacement_text, diagram_id, card_id),
    )
    row = _find_approval(db, inputs.approval_id)
    return 201, approval_as_dict(row)


def revoke_approval(db: sqlite3.Connection, approval_id: str) -> dict:
    approval_id = identifier(approval_id, 'approval_id')
    row = _find_approval(db, approval_id)
    if row is None:
        raise missing('approval_not_found', 'unknown errata approval')
    if row['status'] == 'adopted':
        raise ServiceError(409, 'approval_already_adopted',
                           'an adoption already took effect for this approval')
    if row['status'] == 'approved':
        db.execute(
            "UPDATE errata_approvals SET status = 'revoked' WHERE approval_id = ?",
            (approval_id,),
        )
    return {'approval_id': approval_id, 'status': 'revoked'}


def mark_adopted(db: sqlite3.Connection, approval_id: str, body: dict) -> dict:
    approval_id = identifier(approval_id, 'approval_id')
    adoption_id = identifier(body.get('adoption_id'), 'adoption_id')
    row = _find_approval(db, approval_id)
    if row is None:
        raise missing('approval_not_found', 'unknown errata approval')
    if row['status'] == 'revoked':
        raise ServiceError(409, 'approval_revoked', 'the approval has been revoked')
    if row['status'] == 'adopted':
        if row['adoption_id'] != adoption_id:
            raise ServiceError(409, 'approval_already_adopted',
                               'another adoption already took effect for this approval')
        return approval_as_dict(row)
    db.execute(
        '''UPDATE errata_approvals
           SET status = 'adopted', adoption_id = ? WHERE approval_id = ?''',
        (adoption_id, approval_id),
    )
    return approval_as_dict(_find_approval(db, approval_id))
