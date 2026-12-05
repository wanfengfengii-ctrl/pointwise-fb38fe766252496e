import sqlite3
from dataclasses import dataclass

from app.edition.pages import FrozenPage, read_frozen_page
from app.handover.shifts import ShiftScope
from app.intake.database import ServiceError
from app.intake.receipts import Receipt, ReceiptMember, read_receipt
from app.review.outstanding import select_outstanding
from app.review.queue import ReviewItem, list_review_items


@dataclass(frozen=True)
class HandoverEntry:
    item: ReviewItem
    source_edition_id: int
    printed_text: str

    def as_dict(self) -> dict:
        return {
            **self.item.as_dict(),
            'source_edition_id': self.source_edition_id,
            'printed_text': self.printed_text,
        }


def _source_error(item_id: int) -> ServiceError:
    return ServiceError(409, 'provenance_mismatch', f'cannot reconcile the source of review item {item_id}')


def _verified_receipt(db: sqlite3.Connection, item: ReviewItem) -> Receipt:
    receipt = read_receipt(db, item.request_id)
    if receipt is None or (
        receipt.receipt_id, receipt.parameters.diagram_id, receipt.parameters.page_id, receipt.signed_at
    ) != (item.receipt_id, item.diagram_id, item.page_id, item.signed_at):
        raise _source_error(item.item_id)
    return receipt


def reconcile_shift(db: sqlite3.Connection, scope: ShiftScope) -> dict:
    items = [
        item for item in list_review_items(db, start=scope.start, end=scope.end)
        if scope.includes(item.diagram_id, item.signed_at)
    ]
    receipts: dict[str, dict[str, ReceiptMember]] = {}
    pages: dict[int, FrozenPage] = {}
    entries = []
    for item in items:
        if item.request_id not in receipts:
            receipt = _verified_receipt(db, item)
            receipts[item.request_id] = {member.card_id: member for member in receipt.members}
        member = receipts[item.request_id].get(item.card_id)
        if item.page_id not in pages:
            try:
                pages[item.page_id] = read_frozen_page(db, item.page_id)
            except ServiceError as error:
                if error.code != 'page_not_found':
                    raise
                raise _source_error(item.item_id) from error
        page = pages[item.page_id]
        index = item.page_order - 1
        printed = page.cards[index] if 0 <= index < len(page.cards) else None
        if (
            page.diagram_id != item.diagram_id or printed is None or member is None
            or (printed.card_id, printed.page_order) != (item.card_id, item.page_order)
            or (member.page_order, member.text) != (printed.page_order, printed.text)
        ):
            raise _source_error(item.item_id)
        entries.append(HandoverEntry(item, page.edition_id, printed.text))

    return {
        'entries': [entry.as_dict() for entry in entries],
        'resolved_item_ids': [item.item_id for item in items if item.conclusion is not None],
        'outstanding_item_ids': [item.item_id for item in select_outstanding(items)],
    }
