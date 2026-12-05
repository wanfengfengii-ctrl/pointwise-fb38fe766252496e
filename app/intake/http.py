import argparse
import json
import sqlite3
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from app.edition.history import read_edition_history
from app.edition.pages import read_frozen_page
from app.edition.publish import issue_edition
from app.errata.adoptions import create_adoption, read_adoption
from app.errata.approvals import create_approval, mark_adopted, read_approval, revoke_approval
from app.errata.peer import PeerUnavailable
from app.handover.read import read_handover
from app.handover.seal import seal_handover
from app.handover.shifts import register_shift
from app.intake.accept import submit_comment
from app.intake.database import (
    ServiceError, identifier, initialize_store, integer, invalid, missing,
    object_value, open_store, read_view, write_transaction,
)
from app.intake.receipts import read_receipt
from app.layout.drafts import load_draft_revision, save_draft
from app.review.outstanding import list_outstanding
from app.review.queue import list_review_items
from app.review.resolve import resolve_review_item


def _numeric_path(value: str, name: str) -> int:
    if len(value) > 19 or not value.isascii() or not value.isdecimal():
        raise invalid(f'{name} must be a positive integer')
    return integer(int(value), name, 1)


def _review_filters(query: str) -> dict[str, str]:
    try:
        parameters = parse_qs(query, keep_blank_values=True, max_num_fields=2)
    except ValueError:
        raise invalid('invalid review filters') from None
    filters = {}
    for key, values in parameters.items():
        if key not in ('diagram_id', 'request_id') or len(values) != 1:
            raise invalid('unsupported or repeated review filter')
        filters[key] = identifier(values[0], key)
    return filters


class WorkshopRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._handle(write=False)

    def do_POST(self):
        self._handle(write=True)

    def _read_body(self) -> dict:
        raw_length = self.headers.get('Content-Length', '')
        if self.headers.get('Transfer-Encoding') is not None:
            raise invalid('use a Content-Length JSON request')
        if len(raw_length) > 7 or not raw_length.isascii() or not raw_length.isdecimal():
            raise invalid('a valid Content-Length is required')
        length = int(raw_length)
        if length > 1024 * 1024:
            raise ServiceError(413, 'body_too_large', 'JSON body exceeds one MiB')
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError('incomplete body')
            data = json.loads(raw.decode('utf-8'))
        except (ValueError, RecursionError):
            raise invalid('body must contain a complete JSON document') from None
        return object_value(data, 'body')

    def _handle(self, *, write: bool) -> None:
        try:
            try:
                target = urlsplit(self.path)
                parts = [unquote(part, errors='strict') for part in target.path.split('/')[1:]]
            except ValueError:
                raise invalid('malformed request path') from None
            body = self._read_body() if write else None
            with closing(open_store(self.server.store_path)) as db:
                self._status = None
                if write:
                    with write_transaction(db):
                        status, response = self._write(db, parts, body)
                else:
                    with read_view(db):
                        response = self._read(db, parts, target.query)
                        status = self._status if self._status is not None else 200
        except ServiceError as error:
            status = error.status
            response = {'error': error.code, 'message': str(error)}
        except sqlite3.Error as error:
            code = getattr(error, 'sqlite_errorcode', 0) & 255
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                status, response = 503, {'error': 'store_busy', 'message': 'database is busy, retry later'}
            else:
                self.log_error('database operation failed: %s', error)
                status, response = 500, {'error': 'store_error', 'message': 'database operation failed'}
        try:
            self.send_json(status, response)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _write(self, db, parts: list[str], body: dict) -> tuple[int, dict]:
        match parts:
            case ['drafts']:
                return 201, save_draft(db, body.get('diagram_id'), body.get('pages'))
            case ['editions']:
                return 201, issue_edition(db, body.get('diagram_id'), body.get('revision'), body.get('changes'))
            case ['comments']:
                return submit_comment(db, body, self.server.clock)
            case ['reviews', raw_id, 'resolve']:
                item = resolve_review_item(db, _numeric_path(raw_id, 'item_id'), body.get('conclusion'))
                return 200, item.as_dict()
            case ['shifts']:
                return 200, register_shift(db, body).as_dict()
            case ['handovers']:
                shift_id = identifier(body.get('shift_id'), 'shift_id')
                return 201, seal_handover(db, shift_id)
            case ['errata-approvals']:
                return create_approval(db, body, self.server.peer)
            case ['errata-approvals', raw_id, 'revoke']:
                return 200, revoke_approval(db, raw_id)
            case ['errata-approvals', raw_id, 'mark-adopted']:
                return 200, mark_adopted(db, raw_id, body)
            case ['errata-adoptions']:
                return create_adoption(db, body, self.server.peer)
        raise missing('route_not_found', 'unknown write endpoint')

    def _read(self, db, parts: list[str], query: str) -> dict:
        match parts:
            case ['drafts', diagram_id, raw_revision]:
                revision = _numeric_path(raw_revision, 'revision')
                return load_draft_revision(db, diagram_id, revision).as_dict()
            case ['editions', diagram_id]:
                diagram_id = identifier(diagram_id, 'diagram_id')
                return {'editions': read_edition_history(db, diagram_id)}
            case ['pages', raw_id]:
                return read_frozen_page(db, _numeric_path(raw_id, 'page_id')).as_dict()
            case ['receipts', request_id]:
                receipt = read_receipt(db, identifier(request_id, 'request_id'))
                if receipt is None:
                    raise missing('receipt_not_found', 'no successful receipt for this request')
                return receipt.as_dict()
            case ['reviews'] | ['reviews', 'outstanding']:
                reader = list_review_items if parts == ['reviews'] else list_outstanding
                items = reader(db, **_review_filters(query))
                return {'items': [item.as_dict() for item in items]}
            case ['handovers', raw_id]:
                return read_handover(db, _numeric_path(raw_id, 'handover_id'))
            case ['errata-approvals', raw_id]:
                return read_approval(db, raw_id)
            case ['errata-adoptions', raw_id]:
                status, response = read_adoption(db, raw_id)
                self._status = status
                return response
        raise missing('route_not_found', 'unknown read endpoint')

    def send_json(self, status: int, response: dict) -> None:
        encoded = json.dumps(response, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def _utc_now() -> int:
    return int(time.time())


class WorkshopServer(ThreadingHTTPServer):
    def __init__(self, address, store_path, *, clock=_utc_now, handler=WorkshopRequestHandler,
                 peer=None):
        self.store_path = store_path
        self.clock = clock
        self.peer = peer
        with closing(open_store(store_path)) as db:
            initialize_store(db)
        super().__init__(address, handler)


def main() -> None:
    parser = argparse.ArgumentParser(description='Workshop layout and review service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--peer', default=None)
    parser.add_argument('--init-only', action='store_true')
    options = parser.parse_args()
    if options.init_only:
        with closing(open_store(options.db)) as db:
            initialize_store(db)
        return
    with WorkshopServer((options.host, options.port), options.db, peer=options.peer) as server:
        host, port = server.server_address
        print(f'Workshop service listening on {host}:{port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
