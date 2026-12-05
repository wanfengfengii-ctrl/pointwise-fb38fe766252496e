import sqlite3
from contextlib import contextmanager
from pathlib import Path


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def invalid(message: str, code: str = 'invalid_input') -> ServiceError:
    return ServiceError(422, code, message)


def missing(code: str, message: str) -> ServiceError:
    return ServiceError(404, code, message)


def identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 96:
        raise invalid(f'{name} must be an identifier of 1 to 96 characters')
    if any(not (char.isalnum() or char in '_.-') for char in value):
        raise invalid(f'{name} contains an unsupported character')
    return value


def text_value(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid(f'{name} must contain text')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise invalid(f'{name} must be valid Unicode text') from None
    return value


def object_value(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise invalid(f'{name} must be an object')
    return value


def integer(value: object, name: str, minimum: int = -(2**63)) -> int:
    if type(value) is not int or not minimum <= value < 2**63:
        raise invalid(f'{name} must be an integer in range')
    return value


def open_store(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_store(db: sqlite3.Connection) -> None:
    schema = Path(__file__).with_name('schema.sql').read_text(encoding='utf-8')
    try:
        db.executescript(schema)
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise


@contextmanager
def write_transaction(db: sqlite3.Connection):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


@contextmanager
def read_view(db: sqlite3.Connection):
    db.execute('BEGIN')
    try:
        yield db
    finally:
        db.rollback()
