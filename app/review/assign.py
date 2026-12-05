import sqlite3

from app.intake.receipts import Receipt
from app.review.queue import insert_review_items


def assign_review_items(db: sqlite3.Connection, receipt: Receipt) -> None:
    rows = (
        (receipt.receipt_id, member.card_id, member.page_order)
        for member in receipt.members
    )
    insert_review_items(db, rows)
