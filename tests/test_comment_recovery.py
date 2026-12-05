from concurrent.futures import ThreadPoolExecutor
from http.client import RemoteDisconnected
from threading import Barrier

from tests.support import DropReplyHandler, ReplyGate, WorkshopCase


class CommentRecoveryTests(WorkshopCase):
    def test_v7_acceptance_first_dropped_response_then_withdrawal(self):
        issued = self.pair()
        source = issued['pages'][0]['page_id']
        body = self.comment_body('lost', source, [1, 0, 2, 2])
        gate = ReplyGate('lost')
        self.restart(handler=DropReplyHandler, reply_gate=gate)
        with ThreadPoolExecutor(max_workers=1) as attempts:
            first = attempts.submit(self.client.exchange, 'POST', '/comments', body)
            try:
                self.assertTrue(gate.committed.wait(5), 'first response did not reach delivery')
                original_receipt = self.get('/receipts/lost')
                self.assertEqual([m['card_id'] for m in original_receipt['members']], ['A', 'B'])
                original_queue = self.get('/reviews')['items']
                self.assertEqual([item['card_id'] for item in original_queue], ['A', 'B'])
                withdrawn = self.withdraw_b()
                self.assertEqual(withdrawn['previous_edition_id'], issued['edition_id'])
            finally:
                gate.disconnect.set()
            with self.assertRaises(RemoteDisconnected):
                first.result(timeout=5)
        self.restart()
        self.assertEqual(self.post('/comments', body, 200)['receipt'], original_receipt)
        self.assertEqual(self.get('/receipts/lost'), original_receipt)
        changed = {**body, 'rect': [0, 0, 3, 2]}
        self.assertEqual(self.post('/comments', changed, 409)['error'], 'request_conflict')
        self.assertEqual(self.get('/reviews')['items'], original_queue)
        self.assertEqual([card['card_id'] for card in self.get(f'/pages/{source}')['cards']], ['A', 'B'])

    def test_v7_retry_after_move_returns_same_receipt_without_new_items(self):
        old = self.pair()
        source = old['pages'][0]['page_id']
        body = self.comment_body('moved-after-acceptance', source, [1, 0, 2, 2])
        gate = ReplyGate(body['request_id'])
        gate.disconnect.set()
        self.restart(handler=DropReplyHandler, reply_gate=gate)
        with self.assertRaises(RemoteDisconnected):
            self.client.exchange('POST', '/comments', body)
        self.assertTrue(gate.committed.is_set())
        original = self.get('/receipts/moved-after-acceptance')
        self.replace_position()
        self.restart()
        self.assertEqual(self.post('/comments', body, 200)['receipt'], original)
        self.assertEqual([(item['card_id'], item['page_id']) for item in self.get('/reviews')['items']],
                         [('A', source), ('B', source)])

    def test_same_number_concurrent_delivery_creates_one_receipt_and_one_queue(self):
        old = self.pair()
        source = old['pages'][0]['page_id']
        body = self.comment_body('concurrent', source, [1, 0, 2, 2])
        start = Barrier(2, timeout=5)

        def deliver():
            start.wait()
            return self.client.exchange('POST', '/comments', body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(deliver) for _ in range(2)]
            results = [future.result(timeout=10) for future in futures]
        self.assertEqual(sorted(status for status, _ in results), [200, 201])
        self.assertEqual(results[0][1]['receipt'], results[1][1]['receipt'])
        self.assertEqual([item['card_id'] for item in self.get('/reviews')['items']], ['A', 'B'])
