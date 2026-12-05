import sqlite3
from typing import Iterable

from app.review.queue import ReviewItem, list_review_items


def select_outstanding(items: Iterable[ReviewItem]) -> list[ReviewItem]:
    return [item for item in items if item.conclusion is None]


def list_outstanding(
    db: sqlite3.Connection, *, diagram_id: str | None = None, request_id: str | None = None
) -> list[ReviewItem]:
    return select_outstanding(list_review_items(db, diagram_id=diagram_id, request_id=request_id))
