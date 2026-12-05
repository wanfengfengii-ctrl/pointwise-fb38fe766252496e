import json
import sqlite3
from dataclasses import replace

from app.edition.cards import apply_card_changes, load_card_states
from app.edition.history import append_edition, read_current_edition
from app.edition.pages import write_frozen_page
from app.errata.peer import PeerUnavailable, peer_json
from app.intake.database import ServiceError, identifier, integer, missing
from app.layout.drafts import load_draft_revision
from app.layout.geometry import GridRect


def _conflict(code: str, message: str) -> ServiceError:
    return ServiceError(409, code, message)


def _pending_view(adoption_id: str) -> dict:
    return {'adoption_id': adoption_id, 'status': 'pending'}


class _Unverified(Exception):
    """The opposite desk could not currently confirm the approval."""


def _find_adoption(db: sqlite3.Connection, adoption_id: str) -> sqlite3.Row | None:
    return db.execute(
        'SELECT * FROM errata_adoptions WHERE adoption_id = ?', (adoption_id,)
    ).fetchone()


def pending_adoption_for_diagram(db: sqlite3.Connection, diagram_id: str) -> bool:
    row = db.execute(
        """SELECT 1 FROM errata_adoptions
           WHERE diagram_id = ? AND status = 'pending' LIMIT 1""",
        (diagram_id,),
    ).fetchone()
    return row is not None


def _reject(db: sqlite3.Connection, adoption_id: str, error: ServiceError) -> ServiceError:
    row = _find_adoption(db, adoption_id)
    if row is not None and row['status'] != 'committed':
        db.execute(
            '''UPDATE errata_adoptions
               SET status = 'rejected', response = ? WHERE adoption_id = ?''',
            (json.dumps(
                {'error': error.code, 'message': str(error)}, ensure_ascii=False),
             adoption_id),
        )
    return error


class _AdoptionInputs:
    def __init__(self, body: dict):
        self.adoption_id = identifier(body.get('adoption_id'), 'adoption_id')
        self.diagram_id = identifier(body.get('diagram_id'), 'diagram_id')
        self.approval_id = identifier(body.get('approval_id'), 'approval_id')
        self.revision = integer(body.get('revision'), 'revision', 1)

    def same_as(self, row: sqlite3.Row) -> bool:
        return (
            row['diagram_id'], row['approval_id'], row['revision']
        ) == (self.diagram_id, self.approval_id, self.revision)


def _fetch_approval(peer, approval_id: str) -> dict:
    try:
        status, reply = peer_json(peer, 'GET', f'/errata-approvals/{approval_id}')
    except PeerUnavailable as error:
        raise _Unverified(str(error)) from None
    if status == 404:
        raise missing('approval_not_found', 'unknown errata approval')
    if status != 200:
        raise _Unverified('the reviewer desk did not return a usable approval')
    return reply


def _mark_adopted(peer, approval_id: str, adoption_id: str) -> dict:
    try:
        status, reply = peer_json(
            peer, 'POST', f'/errata-approvals/{approval_id}/mark-adopted',
            {'adoption_id': adoption_id},
        )
    except PeerUnavailable as error:
        raise _Unverified(str(error)) from None
    if status == 409:
        raise _conflict(reply.get('error', 'approval_revoked'),
                        reply.get('message', 'the approval can no longer be adopted'))
    if status != 200:
        raise _Unverified('the reviewer desk did not confirm the adoption')
    return reply


def _base_layout(db: sqlite3.Connection, edition_id: int) -> list[dict]:
    rows = db.execute(
        '''SELECT page_key, page_order, printed FROM edition_pages
           WHERE edition_id = ? ORDER BY page_order''',
        (edition_id,),
    ).fetchall()
    layout = []
    for row in rows:
        contents = json.loads(row['printed'])
        layout.append({
            'page_key': row['page_key'],
            'width': contents['width'],
            'height': contents['height'],
            'cards': sorted(
                ((card['card_id'], GridRect.parse(card['rect']), card['page_order'])
                 for card in contents['cards']),
                key=lambda item: item[2],
            ),
        })
    return layout


def _draft_layout(draft) -> list[dict]:
    return [
        {
            'page_key': page.page_key,
            'width': page.width,
            'height': page.height,
            'cards': [(card.card_id, card.rect, card.page_order) for card in page.cards],
        }
        for page in draft.pages
    ]


def _verify_layout(db: sqlite3.Connection, base_edition_id: int, draft) -> None:
    base = _base_layout(db, base_edition_id)
    wanted = _draft_layout(draft)
    if len(base) != len(wanted):
        raise _conflict('layout_mismatch', 'draft pages differ from the base edition')
    for original, proposed in zip(base, wanted):
        if (original['page_key'], original['width'], original['height']) != (
            proposed['page_key'], proposed['width'], proposed['height']
        ) or original['cards'] != proposed['cards']:
            raise _conflict(
                'layout_mismatch',
                'draft page order, size, card order or rectangles differ from the base edition',
            )


def _verify_approval(db: sqlite3.Connection, approval: dict, inputs: _AdoptionInputs) -> dict:
    if approval.get('diagram_id') != inputs.diagram_id:
        raise _conflict('diagram_mismatch', 'approval belongs to a different diagram')
    status = approval.get('status')
    if status == 'revoked':
        raise _conflict('approval_revoked', 'the approval has been revoked')
    if status == 'adopted':
        raise _conflict('approval_already_adopted',
                        'an adoption already took effect for this approval')
    if status != 'approved':
        raise _Unverified('the approval is not currently adoptable')

    base_edition_id = approval.get('base_edition_id')
    page_id = approval.get('page_id')
    item_id = approval.get('item_id')
    card_id = approval.get('card_id')
    replacement_text = approval.get('replacement_text')
    if (not isinstance(card_id, str)
            or not isinstance(replacement_text, str) or not replacement_text.strip()):
        raise _Unverified('the approval record is incomplete')

    current = read_current_edition(db, inputs.diagram_id)
    if current is None or base_edition_id != current:
        raise _conflict('base_edition_expired',
                        'the approval is bound to a base edition that is no longer current')
    return {
        'page_id': page_id,
        'item_id': item_id,
        'card_id': card_id,
        'replacement_text': replacement_text,
        'base_edition_id': base_edition_id,
    }


def _prepare_errata(db: sqlite3.Connection, inputs: _AdoptionInputs, details: dict,
                    draft, base_edition_id: int) -> dict:
    states = load_card_states(db, inputs.diagram_id)
    card = states.get(details['card_id'])
    if card is None or not card.active:
        raise _conflict('card_inactive', 'the named card is no longer active')
    _verify_layout(db, base_edition_id, draft)
    return {'states': states, 'card': card}


def _publish_errata(db: sqlite3.Connection, inputs: _AdoptionInputs, details: dict,
                    draft, base_edition_id: int, prepared: dict) -> tuple[int, dict]:
    states, card = prepared['states'], prepared['card']
    printed = {card_id: state.text for card_id, state in states.items()}
    printed[details['card_id']] = details['replacement_text']
    edition_id = append_edition(db, inputs.diagram_id, draft.revision, base_edition_id)
    pages = [
        write_frozen_page(db, edition_id, order, page, printed)
        for order, page in enumerate(draft.pages, 1)
    ]
    apply_card_changes(db, inputs.diagram_id,
                       [replace(card, text=details['replacement_text'])])
    db.execute(
        '''INSERT INTO errata_editions(
               edition_id, adoption_id, approval_id, item_id, page_id, card_id, diagram_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)''',
        (edition_id, inputs.adoption_id, inputs.approval_id, details['item_id'],
         details['page_id'], details['card_id'], inputs.diagram_id),
    )
    errata = {
        'adoption_id': inputs.adoption_id,
        'approval_id': inputs.approval_id,
        'page_id': details['page_id'],
        'item_id': details['item_id'],
        'card_id': details['card_id'],
    }
    response = {
        'diagram_id': inputs.diagram_id,
        'edition_id': edition_id,
        'revision': draft.revision,
        'previous_edition_id': base_edition_id,
        'pages': pages,
        'errata': errata,
    }
    return 201, response


def _store_pending(db: sqlite3.Connection, inputs: _AdoptionInputs) -> None:
    db.execute(
        '''INSERT INTO errata_adoptions(
               adoption_id, diagram_id, approval_id, revision, status, edition_id, response)
           VALUES (?, ?, ?, ?, 'pending', NULL, NULL)''',
        (inputs.adoption_id, inputs.diagram_id, inputs.approval_id, inputs.revision),
    )


def create_adoption(db: sqlite3.Connection, body: dict, peer) -> tuple[int, dict]:
    inputs = _AdoptionInputs(body)
    existing = _find_adoption(db, inputs.adoption_id)
    if existing is not None:
        if not inputs.same_as(existing):
            raise ServiceError(409, 'adoption_conflict',
                               'adoption number already has different parameters')
        if existing['status'] == 'committed':
            return 200, json.loads(existing['response'])
        if existing['status'] == 'rejected':
            return 409, json.loads(existing['response'])

    try:
        approval = _fetch_approval(peer, inputs.approval_id)
        details = _verify_approval(db, approval, inputs)
        draft = load_draft_revision(db, inputs.diagram_id, inputs.revision)
        prepared = _prepare_errata(db, inputs, details, draft, details['base_edition_id'])
        _mark_adopted(peer, inputs.approval_id, inputs.adoption_id)
        status, response = _publish_errata(
            db, inputs, details, draft, details['base_edition_id'], prepared)
    except _Unverified:
        if existing is None:
            _store_pending(db, inputs)
        return 202, _pending_view(inputs.adoption_id)
    except ServiceError as error:
        record = {'error': error.code, 'message': str(error)}
        if existing is not None:
            _reject(db, inputs.adoption_id, error)
        else:
            db.execute(
                '''INSERT INTO errata_adoptions(
                       adoption_id, diagram_id, approval_id, revision, status, edition_id, response)
                   VALUES (?, ?, ?, ?, 'rejected', NULL, ?)''',
                (inputs.adoption_id, inputs.diagram_id, inputs.approval_id, inputs.revision,
                 json.dumps(record, ensure_ascii=False)),
            )
        return error.status, record
    except _Unverified:
        if existing is None:
            _store_pending(db, inputs)
        return 202, _pending_view(inputs.adoption_id)

    db.execute(
        '''INSERT INTO errata_adoptions(
               adoption_id, diagram_id, approval_id, revision, status, edition_id, response)
           VALUES (?, ?, ?, ?, 'committed', ?, ?)
           ON CONFLICT(adoption_id) DO UPDATE SET
               status = 'committed', edition_id = excluded.edition_id,
               response = excluded.response''',
        (inputs.adoption_id, inputs.diagram_id, inputs.approval_id, inputs.revision,
         response['edition_id'], json.dumps(response, ensure_ascii=False)),
    )
    return status, response


def read_adoption(db: sqlite3.Connection, adoption_id: str) -> tuple[int, dict]:
    adoption_id = identifier(adoption_id, 'adoption_id')
    row = _find_adoption(db, adoption_id)
    if row is None:
        raise missing('adoption_not_found', 'unknown errata adoption')
    if row['status'] == 'committed':
        return 200, json.loads(row['response'])
    if row['status'] == 'pending':
        return 202, _pending_view(adoption_id)
    return 409, json.loads(row['response'])
