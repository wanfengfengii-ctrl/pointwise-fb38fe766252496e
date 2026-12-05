import sqlite3

from app.edition.cards import apply_card_changes, load_card_states
from app.edition.changes import plan_edition_changes
from app.edition.history import append_edition, read_current_edition
from app.edition.pages import write_frozen_page
from app.errata.adoptions import pending_adoption_for_diagram
from app.intake.database import ServiceError
from app.layout.drafts import load_draft_revision


def issue_edition(
    db: sqlite3.Connection, diagram_id: str, revision: int, raw_changes: object
) -> dict:
    draft = load_draft_revision(db, diagram_id, revision)
    if pending_adoption_for_diagram(db, draft.diagram_id):
        raise ServiceError(409, 'errata_pending',
                           'an errata adoption for this diagram is awaiting confirmation')
    previous_id = read_current_edition(db, draft.diagram_id)
    current_cards = load_card_states(db, draft.diagram_id)
    plan = plan_edition_changes(current_cards, draft.pages, raw_changes)

    edition_id = append_edition(db, draft.diagram_id, draft.revision, previous_id)
    apply_card_changes(db, draft.diagram_id, plan.updates)
    pages = [
        write_frozen_page(db, edition_id, page_order, page, plan.printed_texts)
        for page_order, page in enumerate(draft.pages, 1)
    ]
    return {
        'diagram_id': draft.diagram_id,
        'edition_id': edition_id,
        'revision': draft.revision,
        'previous_edition_id': previous_id,
        'pages': pages,
    }
