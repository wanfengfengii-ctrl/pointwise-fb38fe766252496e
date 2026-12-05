import json
import sqlite3
from dataclasses import dataclass

from app.intake.database import identifier, integer, missing
from app.layout.moves import plan_card_moves
from app.layout.placements import DraftPage, index_placements, parse_placements
from app.layout.preview import build_preview


@dataclass(frozen=True)
class DraftRevision:
    diagram_id: str
    revision: int
    pages: tuple[DraftPage, ...]

    def as_dict(self) -> dict:
        return {
            'diagram_id': self.diagram_id,
            'revision': self.revision,
            'pages': build_preview(self.pages),
        }


def load_draft_revision(db: sqlite3.Connection, diagram_id: str, revision: int) -> DraftRevision:
    diagram_id = identifier(diagram_id, 'diagram_id')
    revision = integer(revision, 'revision', 1)
    row = db.execute(
        'SELECT layout FROM drafts WHERE diagram_id = ? AND revision = ?',
        (diagram_id, revision),
    ).fetchone()
    if row is None:
        raise missing('draft_not_found', 'unknown draft revision')
    return DraftRevision(diagram_id, revision, parse_placements(json.loads(row['layout'])))


def save_draft(db: sqlite3.Connection, diagram_id: object, raw_pages: object) -> dict:
    diagram_id = identifier(diagram_id, 'diagram_id')
    pages = parse_placements(raw_pages)
    prior = db.execute(
        'SELECT revision, layout FROM drafts WHERE diagram_id = ? ORDER BY revision DESC LIMIT 1',
        (diagram_id,),
    ).fetchone()
    previous_pages = parse_placements(json.loads(prior['layout'])) if prior else ()
    moves = plan_card_moves(index_placements(previous_pages), index_placements(pages))
    revision = prior['revision'] + 1 if prior else 1
    draft = DraftRevision(diagram_id, revision, pages).as_dict()
    db.execute(
        'INSERT INTO drafts(diagram_id, revision, layout) VALUES (?, ?, ?)',
        (diagram_id, revision, json.dumps(draft['pages'], ensure_ascii=False)),
    )
    return {**draft, 'moves': [move.as_dict() for move in moves]}
