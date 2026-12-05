import json
import sqlite3
from dataclasses import asdict, dataclass

from app.intake.requests import SubmissionParameters
from app.layout.geometry import GridRect


@dataclass(frozen=True)
class ReceiptMember:
    card_id: str
    page_order: int
    text: str


@dataclass(frozen=True)
class Receipt:
    receipt_id: int
    parameters: SubmissionParameters
    accepted_edition_id: int
    signed_at: int
    members: tuple[ReceiptMember, ...]

    def as_dict(self) -> dict:
        return {
            'receipt_id': self.receipt_id,
            'request_id': self.parameters.request_id,
            'diagram_id': self.parameters.diagram_id,
            'page_id': self.parameters.page_id,
            'rect': self.parameters.rect.as_dict(),
            'accepted_edition_id': self.accepted_edition_id,
            'signed_at': self.signed_at,
            'members': [asdict(member) for member in self.members],
        }


def store_receipt(
    db: sqlite3.Connection,
    parameters: SubmissionParameters,
    accepted_edition_id: int,
    signed_at: int,
    members: tuple[ReceiptMember, ...],
) -> Receipt:
    cursor = db.execute(
        '''INSERT INTO receipts(request_id, accepted_edition_id, signed_at, members)
           VALUES (?, ?, ?, ?)''',
        (parameters.request_id, accepted_edition_id, signed_at,
         json.dumps([asdict(member) for member in members], ensure_ascii=False)),
    )
    return Receipt(cursor.lastrowid, parameters, accepted_edition_id, signed_at, members)


def read_receipt(db: sqlite3.Connection, request_id: str) -> Receipt | None:
    row = db.execute(
        '''SELECT r.receipt_id, r.accepted_edition_id, r.signed_at, r.members,
                  q.diagram_id, q.page_id, q.rect
           FROM receipts AS r JOIN requests AS q ON q.request_id = r.request_id
           WHERE q.request_id = ?''',
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    parameters = SubmissionParameters(
        request_id, row['diagram_id'], row['page_id'], GridRect.parse(json.loads(row['rect']))
    )
    members = tuple(ReceiptMember(**member) for member in json.loads(row['members']))
    return Receipt(row['receipt_id'], parameters, row['accepted_edition_id'], row['signed_at'], members)
