import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from app.intake.desk_link import loopback_relay
from demo import WorkshopClient, running_workshop


class ErrataCase(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory(prefix='errata-test-'))
        self.folder = Path(folder)
        self.clock = lambda: 120
        self.publisher = None
        self.reviewer = None
        self.publisher_peer = None
        self.reviewer_peer = None

    def start(self):
        if self.publisher is None:
            self.publisher = self.enterContext(
                running_workshop(self.folder / 'publisher.sqlite3', self.clock))
        if self.reviewer is None:
            self.reviewer = self.enterContext(
                running_workshop(self.folder / 'reviewer.sqlite3', self.clock))
        self.pub = WorkshopClient(self.publisher)
        self.rev = WorkshopClient(self.reviewer)
        self.publisher.peer = self.publisher_peer or f'http://127.0.0.1:{self.reviewer.server_port}'
        self.reviewer.peer = self.reviewer_peer or f'http://127.0.0.1:{self.publisher.server_port}'

    def seed(self):
        pages = [{'page_key': 'front', 'width': 6, 'height': 3, 'cards': [
            {'card_id': 'A', 'rect': [0, 0, 2, 2]}, {'card_id': 'B', 'rect': [2, 0, 2, 2]},
        ]}]
        draft = self.pub.send('POST', '/drafts', {'diagram_id': 'guide', 'pages': pages}, expected=201)
        edition = self.pub.send('POST', '/editions', {
            'diagram_id': 'guide', 'revision': draft['revision'],
            'changes': [{'op': 'add', 'card_id': card, 'text': '走东门'} for card in ('A', 'B')],
        }, expected=201)
        page_id = edition['pages'][0]['page_id']
        self.pub.send('POST', '/comments', {
            'request_id': 'circle-a', 'diagram_id': 'guide', 'page_id': page_id, 'rect': [0, 0, 2, 2],
        }, expected=201)
        item, = self.pub.send('GET', '/reviews?request_id=circle-a')['items']
        self.pub.send('POST', f"/reviews/{item['item_id']}/resolve", {'conclusion': '出口标示有误'})
        return {
            'page_id': page_id, 'item_id': item['item_id'],
            'edition_id': edition['edition_id'], 'revision': draft['revision'],
        }

    def approval_body(self, sample, approval_id='apr-a'):
        return {'approval_id': approval_id, 'item_id': sample['item_id'], 'page_id': sample['page_id'],
                'base_edition_id': sample['edition_id'], 'replacement_text': '走西门'}

    def adoption_body(self, sample, adoption_id='use-a', approval_id='apr-a'):
        return {'adoption_id': adoption_id, 'diagram_id': 'guide', 'approval_id': approval_id,
                'revision': sample['revision']}

    def test_approval_and_adoption_changes_one_card_only(self):
        self.start()
        sample = self.seed()
        created = self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.assertEqual(created['card_id'], 'A')
        self.assertEqual(created['diagram_id'], 'guide')
        self.assertEqual(created['status'], 'approved')
        adopted = self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=201)
        self.assertEqual(adopted['errata'], {
            'adoption_id': 'use-a', 'approval_id': 'apr-a', 'page_id': sample['page_id'],
            'item_id': sample['item_id'], 'card_id': 'A',
        })
        new_page = self.pub.send('GET', f"/pages/{adopted['pages'][0]['page_id']}")
        self.assertEqual([(c['card_id'], c['text']) for c in new_page['cards']],
                         [('A', '走西门'), ('B', '走东门')])
        old_page = self.pub.send('GET', f"/pages/{sample['page_id']}")
        self.assertEqual([c['text'] for c in old_page['cards']], ['走东门', '走东门'])
        history = self.pub.send('GET', '/editions/guide')['editions']
        self.assertEqual(history[-1]['errata'], adopted['errata'])
        self.assertNotIn('errata', history[0])
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=200),
                         adopted)
        self.assertEqual(self.rev.send('GET', '/errata-approvals/apr-a')['status'], 'adopted')
        self.assertEqual(self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=409)['error'],
                         'approval_already_adopted')
        replayed = self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=200)
        self.assertEqual({**replayed, 'status': 'approved'}, created)

    def test_revocation_first_blocks_late_adoption(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=200)
        self.assertEqual(self.rev.send('GET', '/errata-approvals/apr-a')['status'], 'revoked')
        self.assertEqual(self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=200),
                         {'approval_id': 'apr-a', 'status': 'revoked'})
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=409)['error'],
                         'approval_revoked')
        self.assertEqual(self.pub.send('GET', '/editions/guide')['editions'], [
            {'edition_id': sample['edition_id'], 'revision': sample['revision'],
             'previous_edition_id': None,
             'pages': [{'page_id': sample['page_id'], 'page_key': 'front', 'page_order': 1}]},
        ])

    def test_adoption_first_then_revoke_conflicts_even_when_offline(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=201)
        self.publisher_peer = 'http://127.0.0.1:1'
        self.start()
        self.assertEqual(self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=409)['error'],
                         'approval_already_adopted')

    def test_stale_base_edition_and_scope_checks(self):
        self.start()
        sample = self.seed()
        # A normal edition moves the formal head before adoption; approval binds the old version.
        second_draft = self.pub.send('POST', '/drafts', {'diagram_id': 'guide', 'pages': [
            {'page_key': 'front', 'width': 6, 'height': 3, 'cards': [
                {'card_id': 'A', 'rect': [0, 0, 2, 2]}, {'card_id': 'B', 'rect': [2, 0, 2, 2]},
            ]}]}, expected=201)
        self.pub.send('POST', '/editions', {
            'diagram_id': 'guide', 'revision': second_draft['revision'],
            'changes': [{'op': 'edit', 'card_id': 'B', 'text': '西门暂停开放'}],
        }, expected=201)
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=409)['error'],
                         'base_edition_expired')
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 2)
        # Unknown references are 404, malformed input is 422.
        unknown = {**self.approval_body(sample), 'approval_id': 'apr-ghost', 'item_id': 999}
        self.assertEqual(self.rev.send('POST', '/errata-approvals', unknown, expected=404)['error'],
                         'review_not_found')
        unknown_base = {**self.approval_body(sample), 'approval_id': 'apr-stale', 'base_edition_id': 99}
        self.assertEqual(self.rev.send('POST', '/errata-approvals', unknown_base, expected=404)['error'],
                         'edition_not_found')
        bad = {**self.approval_body(sample), 'approval_id': 'apr-bad', 'replacement_text': ''}
        self.assertEqual(self.rev.send('POST', '/errata-approvals', bad, expected=422)['error'],
                         'invalid_input')

    def test_offline_adoption_is_pending_and_blocks_only_that_diagram(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.publisher_peer = 'http://127.0.0.1:1'
        self.start()
        pending = self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=202)
        self.assertEqual(pending, {'adoption_id': 'use-a', 'status': 'pending'})
        self.assertEqual(self.pub.send('GET', '/errata-adoptions/use-a', expected=202), pending)
        self.assertEqual(self.pub.send('GET', '/editions/guide')['editions'], [
            {'edition_id': sample['edition_id'], 'revision': sample['revision'], 'previous_edition_id': None,
             'pages': [{'page_id': sample['page_id'], 'page_key': 'front', 'page_order': 1}]},
        ])
        rejection = self.pub.send('POST', '/editions', {
            'diagram_id': 'guide', 'revision': sample['revision'],
            'changes': [{'op': 'edit', 'card_id': 'B', 'text': '改词'}],
        }, expected=409)
        self.assertEqual(rejection['error'], 'errata_pending')
        other_draft = self.pub.send('POST', '/drafts', {'diagram_id': 'other', 'pages': [
            {'page_key': 'front', 'width': 3, 'height': 2, 'cards': [
                {'card_id': 'Z', 'rect': [0, 0, 1, 1]}]}]}, expected=201)
        self.pub.send('POST', '/editions', {
            'diagram_id': 'other', 'revision': other_draft['revision'],
            'changes': [{'op': 'add', 'card_id': 'Z', 'text': '他图'}],
        }, expected=201)
        self.publisher_peer = None
        self.start()
        settled = self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=201)
        self.assertEqual(settled['errata']['card_id'], 'A')
        self.assertEqual(self.pub.send('GET', '/errata-adoptions/use-a', expected=200), settled)
        self.assertEqual(self.rev.send('GET', '/errata-approvals/apr-a')['status'], 'adopted')


    def test_revocation_during_outage_settles_late_adoption_as_conflict(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.publisher_peer = 'http://127.0.0.1:1'
        self.start()
        self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=202)
        self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=200)
        self.publisher_peer = None
        self.start()
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=409)['error'],
                         'approval_revoked')
        self.assertEqual(self.pub.send('GET', '/errata-adoptions/use-a', expected=409)['error'],
                         'approval_revoked')
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 1)
        changed = {**self.adoption_body(sample), 'revision': sample['revision']}
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', changed, expected=409)['error'],
                         'approval_revoked')
        self.assertEqual(self.pub.send('GET', '/errata-adoptions/missing-ref', expected=404)['error'],
                         'adoption_not_found')

    def test_unknown_adoption_and_approval_references(self):
        self.start()
        sample = self.seed()
        missing_approval = self.adoption_body(sample, adoption_id='use-x', approval_id='no-apr')
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', missing_approval, expected=404)['error'],
                         'approval_not_found')
        self.assertEqual(self.rev.send('GET', '/errata-approvals/no-apr', expected=404)['error'],
                         'approval_not_found')
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', {
            **self.adoption_body(sample), 'revision': 99}, expected=404)['error'], 'draft_not_found')
        self.assertEqual(self.pub.send('POST', '/errata-adoptions', {
            **self.adoption_body(sample), 'adoption_id': 'bad id'}, expected=422)['error'], 'invalid_input')


    def test_interrupted_handoff_then_revocation_publishes_nothing(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        target = f'http://127.0.0.1:{self.reviewer.server_port}'
        with loopback_relay(target) as relay, ThreadPoolExecutor(max_workers=1) as pool:
            self.publisher.peer = relay.origin
            gate = relay.interrupt('before', 'POST', '/errata-approvals/apr-a/mark-adopted')
            future = pool.submit(self.pub.exchange, 'POST', '/errata-adoptions',
                                 self.adoption_body(sample))
            try:
                gate.wait()
                self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=200)
                self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 1)
            finally:
                gate.resume()
            status, response = future.result(timeout=8)
        self.assertEqual(status, 409)
        self.assertEqual(response['error'], 'approval_revoked')
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 1)
        self.assertEqual(self.rev.send('GET', '/errata-approvals/apr-a')['status'], 'revoked')

    def test_offline_fetch_yields_pending_then_settles_after_restore(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        target = f'http://127.0.0.1:{self.reviewer.server_port}'
        with loopback_relay(target) as relay:
            self.publisher.peer = relay.origin
            relay.offline.set()
            status, response = self.pub.exchange('POST', '/errata-adoptions',
                                                 self.adoption_body(sample))
            self.assertEqual((status, response), (202, {'adoption_id': 'use-a', 'status': 'pending'}))
            self.rev.send('POST', '/errata-approvals/apr-a/revoke', {}, expected=200)
            relay.offline.clear()
            status, response = self.pub.exchange('POST', '/errata-adoptions',
                                                 self.adoption_body(sample))
            self.assertEqual(status, 409)
            self.assertEqual(response['error'], 'approval_revoked')


    def test_layout_mismatch_and_second_adoption_are_rejected_without_new_edition(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        moved = self.pub.send('POST', '/drafts', {'diagram_id': 'guide', 'pages': [
            {'page_key': 'front', 'width': 6, 'height': 3, 'cards': [
                {'card_id': 'A', 'rect': [0, 0, 2, 2]}, {'card_id': 'B', 'rect': [1, 1, 2, 2]},
            ]}]}, expected=201)
        rejection = self.pub.send('POST', '/errata-adoptions', {
            'adoption_id': 'use-moved', 'diagram_id': 'guide', 'approval_id': 'apr-a',
            'revision': moved['revision']}, expected=409)
        self.assertEqual(rejection['error'], 'layout_mismatch')
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 1)
        self.assertEqual(self.pub.send('GET', '/errata-adoptions/use-moved', expected=409)['error'],
                         'layout_mismatch')
        first = self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=201)
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 2)
        self.assertEqual(first['previous_edition_id'], sample['edition_id'])
        again = self.pub.send('POST', '/errata-adoptions', {
            **self.adoption_body(sample), 'adoption_id': 'use-b'}, expected=409)
        self.assertEqual(again['error'], 'approval_already_adopted')
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 2)
        self.assertEqual(self.pub.send('GET', '/errata-adoptions/use-b', expected=409)['error'],
                         'approval_already_adopted')

    def test_base_edition_expired_after_approval_blocks_adoption(self):
        self.start()
        sample = self.seed()
        self.rev.send('POST', '/errata-approvals', self.approval_body(sample), expected=201)
        later = self.pub.send('POST', '/drafts', {'diagram_id': 'guide', 'pages': [
            {'page_key': 'front', 'width': 6, 'height': 3, 'cards': [
                {'card_id': 'A', 'rect': [0, 0, 2, 2]}, {'card_id': 'B', 'rect': [2, 0, 2, 2]},
            ]}]}, expected=201)
        self.pub.send('POST', '/editions', {
            'diagram_id': 'guide', 'revision': later['revision'],
            'changes': [{'op': 'edit', 'card_id': 'A', 'text': '门口问路'}],
        }, expected=201)
        rejection = self.pub.send('POST', '/errata-adoptions', self.adoption_body(sample), expected=409)
        self.assertEqual(rejection['error'], 'base_edition_expired')
        self.assertEqual(len(self.pub.send('GET', '/editions/guide')['editions']), 2)


if __name__ == '__main__':
    unittest.main()
