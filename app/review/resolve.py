import sqlite3
from dataclasses import replace

from app.intake.database import ServiceError, missing, text_value
from app.review.queue import ReviewItem, get_review_item


def resolve_review_item(db: sqlite3.Connection, item_id: int, raw_conclusion: object) -> ReviewItem:
    conclusion = text_value(raw_conclusion, 'conclusion')
    item = get_review_item(db, item_id)
    if item is None:
        raise missing('review_not_found', 'unknown review item')
    if item.conclusion is not None:
        if item.conclusion != conclusion:
            raise ServiceError(409, 'conclusion_conflict', 'the item already has a different conclusion')
        return item
    db.execute('UPDATE review_items SET conclusion = ? WHERE item_id = ?', (conclusion, item_id))
    return replace(item, conclusion=conclusion)
