import socket
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from app.intake.database import open_store
from demo import QuietHandler, WorkshopClient, running_workshop


def placement(card_id, rect):
    return {'card_id': card_id, 'rect': rect}


def page(page_key, cards, width=6, height=3):
    return {'page_key': page_key, 'width': width, 'height': height, 'cards': cards}


def add(card_id, text):
    return {'op': 'add', 'card_id': card_id, 'text': text}


class ReplyGate:
    def __init__(self, request_id):
        self.request_id = request_id
        self.committed = Event()
        self.disconnect = Event()


class DropReplyHandler(QuietHandler):
    def send_json(self, status, response):
        gate = self.server.reply_gate
        if (self.path == '/comments' and status == 201
                and response['receipt']['request_id'] == gate.request_id):
            gate.committed.set()
            if not gate.disconnect.wait(8):
                raise TimeoutError('test did not release the response gate')
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_WR)
            return
        super().send_json(status, response)


class WorkshopCase(unittest.TestCase):
    diagram = 'reading-map'

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory(prefix='workshop-test-'))
        self.path = Path(folder) / 'workshop.sqlite3'
        self.now = 120
        self.service = None
        self.addCleanup(self.stop)
        self.restart()

    def stop(self):
        if self.service is not None:
            service, self.service = self.service, None
            service.__exit__(None, None, None)

    def restart(self, *, handler=QuietHandler, reply_gate=None):
        self.stop()
        service = running_workshop(self.path, lambda: self.now, handler=handler)
        self.server = service.__enter__()
        self.service = service
        self.server.reply_gate = reply_gate
        self.client = WorkshopClient(self.server)

    def db(self):
        return closing(open_store(self.path))

    def get(self, path, status=200):
        return self.client.send('GET', path, expected=status)

    def post(self, path, body, status=201):
        return self.client.send('POST', path, body, expected=status)

    def draft(self, pages, *, diagram=None):
        return self.post('/drafts', {'diagram_id': diagram or self.diagram, 'pages': pages})

    def issue(self, revision, changes, *, diagram=None, status=201):
        return self.post('/editions', {
            'diagram_id': diagram or self.diagram, 'revision': revision, 'changes': changes,
        }, status)

    def publish(self, pages, changes, *, diagram=None):
        draft = self.draft(pages, diagram=diagram)
        return self.issue(draft['revision'], changes, diagram=diagram)

    def pair(self, *, left=None, right=None, order=('A', 'B')):
        placements = {'A': [0, 0, 2, 2] if left is None else left,
                      'B': [2, 0, 2, 2] if right is None else right}
        return self.publish(
            [page('front', [placement(card, placements[card]) for card in order]), page('back', [])],
            [add('A', '问路'), add('B', '等候')],
        )

    def comment_body(self, request_id, page_id, rect, *, diagram=None):
        return {'request_id': request_id, 'diagram_id': diagram or self.diagram, 'page_id': page_id, 'rect': rect}

    def comment(self, request_id, page_id, rect, *, status=201, diagram=None):
        return self.post('/comments', self.comment_body(request_id, page_id, rect, diagram=diagram), status)

    def withdraw_b(self):
        return self.publish([page('front', [placement('A', [0, 0, 2, 2])]), page('back', [])],
                            [{'op': 'withdraw', 'card_id': 'B'}])

    def replace_position(self, *, edit=False):
        layout = [page('front', [placement('A', [0, 0, 2, 2]), placement('D', [2, 0, 2, 2])]),
                  page('back', [placement('B', [0, 0, 2, 2])])]
        changes = [{'op': 'move', 'card_id': 'B', 'page_key': 'back', 'rect': [0, 0, 2, 2]},
                   add('D', '等候')]
        if edit:
            changes.append({'op': 'edit', 'card_id': 'B', 'text': '沿蓝线等候'})
        return self.publish(layout, changes)

    def register_shift(self, *, shift_id='shift-one', diagram_ids=None, start=100, end=200):
        return self.post('/shifts', {'shift_id': shift_id, 'diagram_ids': diagram_ids or [self.diagram],
                                     'start': start, 'end': end}, 200)
