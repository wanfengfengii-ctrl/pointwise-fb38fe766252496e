import json
import sqlite3
from dataclasses import dataclass

from app.intake.database import identifier, integer
from app.layout.geometry import GridRect


@dataclass(frozen=True)
class SubmissionParameters:
    request_id: str
    diagram_id: str
    page_id: int
    rect: GridRect

    @classmethod
    def parse(cls, body: dict) -> 'SubmissionParameters':
        return cls(
            identifier(body.get('request_id'), 'request_id'),
            identifier(body.get('diagram_id'), 'diagram_id'),
            integer(body.get('page_id'), 'page_id', 1),
            GridRect.parse(body.get('rect')),
        )


def find_request(db: sqlite3.Connection, request_id: str) -> SubmissionParameters | None:
    row = db.execute(
        'SELECT diagram_id, page_id, rect FROM requests WHERE request_id = ?', (request_id,)
    ).fetchone()
    if row is None:
        return None
    return SubmissionParameters(
        request_id, row['diagram_id'], row['page_id'], GridRect.parse(json.loads(row['rect']))
    )


def register_request(db: sqlite3.Connection, parameters: SubmissionParameters) -> None:
    db.execute(
        'INSERT INTO requests(request_id, diagram_id, page_id, rect) VALUES (?, ?, ?, ?)',
        (parameters.request_id, parameters.diagram_id, parameters.page_id,
         json.dumps(parameters.rect.as_dict())),
    )


def same_request_parameters(original: SubmissionParameters, received: SubmissionParameters) -> bool:
    return (original.diagram_id, original.page_id, original.rect) == (
        received.diagram_id, received.page_id, received.rect
    )
