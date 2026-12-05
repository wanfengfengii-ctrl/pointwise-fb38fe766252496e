import json
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from app.intake.desk_link import seed_errata
from app.intake.http import WorkshopRequestHandler, WorkshopServer


class QuietHandler(WorkshopRequestHandler):
    def log_request(self, code='-', size='-'):
        pass


@contextmanager
def running_workshop(db_path, clock, handler=QuietHandler):
    with WorkshopServer(('127.0.0.1', 0), db_path, clock=clock, handler=handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class WorkshopClient:
    def __init__(self, server):
        self.address = server.server_address

    def exchange(self, method, path, values=None):
        with closing(HTTPConnection(*self.address, timeout=10)) as connection:
            body = None if values is None else json.dumps(values).encode('utf-8')
            connection.request(method, path, body, {'Content-Type': 'application/json'})
            response = connection.getresponse()
            return response.status, json.loads(response.read())

    def send(self, method, path, values=None, *, expected=200):
        status, response = self.exchange(method, path, values)
        if status != expected:
            raise AssertionError(f'{method} {path}: expected HTTP {expected}, got {status} {response}')
        return response

    def discard_comment_reply(self, values):
        with closing(HTTPConnection(*self.address, timeout=10)) as connection:
            connection.request('POST', '/comments', json.dumps(values).encode('utf-8'),
                               {'Content-Type': 'application/json'})
            with closing(connection.getresponse()) as reply:
                if reply.status != 201:
                    raise AssertionError(f'expected first acceptance, got HTTP {reply.status}')


def _publish(client, diagram_id, pages, changes):
    draft = client.send('POST', '/drafts', {'diagram_id': diagram_id, 'pages': pages}, expected=201)
    return client.send('POST', '/editions', {
        'diagram_id': diagram_id, 'revision': draft['revision'], 'changes': changes,
    }, expected=201)


def _expect(actual, expected):
    if actual != expected:
        raise AssertionError(f'expected {expected!r}, got {actual!r}')


def run_errata(folder):
    """Drive a real two-desk errata adoption over HTTP."""
    with (running_workshop(folder / 'publisher.sqlite3', lambda: 120) as publisher,
          running_workshop(folder / 'reviewer.sqlite3', lambda: 120) as reviewer):
        pub, rev = WorkshopClient(publisher), WorkshopClient(reviewer)
        publisher.peer = f'http://127.0.0.1:{reviewer.server_port}'
        reviewer.peer = f'http://127.0.0.1:{publisher.server_port}'
        sample = seed_errata(pub)
        approval = rev.send('POST', '/errata-approvals', sample['approval'], expected=201)
        _expect(approval['card_id'], 'A')
        _expect(approval['status'], 'approved')
        adopted = pub.send('POST', '/errata-adoptions', sample['adoption'], expected=201)
        new_page = pub.send('GET', f"/pages/{adopted['pages'][0]['page_id']}")
        old_page = pub.send('GET', f"/pages/{sample['page']['page_id']}")
        history = pub.send('GET', '/editions/guide')['editions']
        replay = pub.send('POST', '/errata-adoptions', sample['adoption'], expected=200)
        return {
            'case_id': 'errata',
            'input': sample,
            'new_card_texts': [(card['card_id'], card['text']) for card in new_page['cards']],
            'old_card_texts': [(card['card_id'], card['text']) for card in old_page['cards']],
            'errata': adopted['errata'],
            'history_errata': history[-1].get('errata'),
            'approval_status': rev.send('GET', '/errata-approvals/apr-a')['status'],
            'replay_edition_id': replay['edition_id'],
            'code_paths': [
                'app/errata/approvals.py', 'app/errata/adoptions.py', 'app/errata/peer.py',
                'app/edition/history.py', 'app/edition/publish.py',
            ],
        }


def run_workday(db_path):
    example = Path(__file__).with_name('examples') / 'workday.json'
    data = json.loads(example.read_text(encoding='utf-8'))
    diagram_id = data['diagram_id']

    def clock():
        return data['signed_at']

    with running_workshop(db_path, clock) as server:
        client = WorkshopClient(server)
        client.send('POST', '/shifts', data['shift'])
        first = _publish(client, diagram_id, data['first_pages'], data['first_changes'])
        old_page_id = first['pages'][0]['page_id']
        old_page = client.send('GET', f'/pages/{old_page_id}')
        _expect([card['card_id'] for card in old_page['cards']], ['B', 'A'])

        def comment(request_id, rect):
            return {'request_id': request_id, 'diagram_id': diagram_id, 'page_id': old_page_id, 'rect': rect}

        empty = client.send('POST', '/comments', comment('edge', data['edge_selection']), expected=422)
        _expect(empty['error'], 'no_selection')
        _expect(client.send('GET', '/reviews')['items'], [])
        client.send('POST', '/comments', comment('early', data['single_selection']), expected=201)
        early_item, = client.send('GET', '/reviews')['items']
        _expect(early_item['card_id'], 'A')
        client.send('POST', f"/reviews/{early_item['item_id']}/resolve", {'conclusion': '方向清楚'})

        revised = _publish(client, diagram_id, data['revised_pages'], data['revised_changes'])
        current_page = client.send('GET', f"/pages/{revised['pages'][0]['page_id']}")
        _expect([(card['card_id'], card['text']) for card in current_page['cards']], [('D', '等候'), ('A', '问路')])
        late = comment('old-circle', data['cross_selection'])
        client.discard_comment_reply(late)

    with running_workshop(db_path, clock) as server:
        client = WorkshopClient(server)
        _expect(client.send('GET', f'/pages/{old_page_id}'), old_page)
        receipt = client.send('POST', '/comments', late)['receipt']
        _expect(receipt, client.send('GET', '/receipts/old-circle'))
        original_members = [[member['card_id'], member['text']] for member in receipt['members']]
        queue = client.send('GET', '/reviews')['items']
        late_items = [item for item in queue if item['request_id'] == 'old-circle']
        targets = [item['card_id'] for item in late_items]
        _expect(original_members, [['B', '等候'], ['A', '问路']])
        _expect([item['card_id'] for item in queue], ['A', 'B', 'A'])
        _expect([item['page_id'] for item in late_items], [old_page_id, old_page_id])
        _expect(receipt['page_id'], old_page_id)
        _expect(receipt['accepted_edition_id'], revised['edition_id'])

        handover = client.send('POST', '/handovers', {'shift_id': data['shift']['shift_id']}, expected=201)
        snapshot = [[entry['card_id'], entry['printed_text'], entry['status']] for entry in handover['entries']]
        _expect(snapshot, [['A', '问路', 'resolved'], ['B', '等候', 'pending'], ['A', '问路', 'pending']])
        _expect(handover['outstanding_item_ids'], [item['item_id'] for item in late_items])
        _expect(handover['entries'][0]['conclusion'], '方向清楚')
        _expect([entry['page_id'] for entry in handover['entries']], [old_page_id] * 3)
        client.send('POST', f"/reviews/{late_items[0]['item_id']}/resolve", {'conclusion': '等候提示明确'})
        pending = client.send('GET', '/reviews/outstanding')['items']
        _expect([item['item_id'] for item in pending], [late_items[1]['item_id']])
        retrieved = client.send('GET', f"/handovers/{handover['handover_id']}")
        _expect(retrieved, handover)

    return {
        'case_id': 'v5',
        'input': {'old_page': old_page, 'current_page': current_page, 'submission': late},
        'expected': [['B', '等候'], ['A', '问路']],
        'actual': original_members,
        'downstream_expected': {
            'review_targets': ['B', 'A'],
            'sealed_entries': [['A', '问路', 'resolved'], ['B', '等候', 'pending'], ['A', '问路', 'pending']],
            'pending_after_resume': ['A'],
            'sealed_record_preserved': True,
        },
        'downstream_actual': {
            'review_targets': targets,
            'sealed_entries': snapshot,
            'pending_after_resume': [item['card_id'] for item in pending],
            'sealed_record_preserved': retrieved == handover,
        },
        'code_paths': [
            'app/layout/geometry.py', 'app/edition/pages.py', 'app/intake/selection.py',
            'app/intake/accept.py', 'app/review/queue.py', 'app/handover/reconcile.py',
            'app/handover/read.py',
        ],
        'oracle': '手算旧页横向交叠 [3,4) 与 [1,2)，纵向均为 [0,2)。按纸面顺序为 B、A。早单只圈 A 且先办结，冻结时晚单两项均待办。',
    }


def main():
    with TemporaryDirectory(prefix='workshop-demo-') as directory:
        folder = Path(directory)
        result = run_workday(folder / 'workshop.sqlite3')
        errata = run_errata(folder)
    print('POINTWISE_SCENARIO ' + json.dumps(result, ensure_ascii=False, separators=(',', ':')))
    print('POINTWISE_ERRATA ' + json.dumps(errata, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
