import json

from tests.support import WorkshopCase, add, page, placement


class HandoverTests(WorkshopCase):
    def test_v8_sealed_book_keeps_original_status_after_continuation(self):
        issued = self.pair(order=('B', 'A'))
        page_id = issued['pages'][0]['page_id']
        self.comment('handover-source', page_id, [1, 0, 2, 2])
        first, second = self.get('/reviews')['items']
        self.post(f"/reviews/{first['item_id']}/resolve", {'conclusion': '原结论'}, 200)
        self.register_shift()
        sealed = self.post('/handovers', {'shift_id': 'shift-one'})
        self.assertEqual(sealed['resolved_item_ids'], [first['item_id']])
        self.assertEqual(sealed['outstanding_item_ids'], [second['item_id']])
        self.assertEqual([(e['page_id'], e['card_id'], e['printed_text'], e['conclusion']) for e in sealed['entries']],
                         [(page_id, 'B', '等候', '原结论'), (page_id, 'A', '问路', None)])
        self.post(f"/reviews/{second['item_id']}/resolve", {'conclusion': '接班结论'}, 200)
        self.restart()
        self.assertEqual(self.get('/reviews/outstanding')['items'], [])
        self.assertEqual(self.get(f"/handovers/{sealed['handover_id']}"), sealed)
        new = self.post('/handovers', {'shift_id': 'shift-one'})
        self.assertEqual(new['resolved_item_ids'], [first['item_id'], second['item_id']])
        self.assertEqual(new['outstanding_item_ids'], [])

    def test_v8_independent_provenance_for_same_card_printed_twice(self):
        first = self.pair()
        first_page = first['pages'][0]['page_id']
        first_receipt = self.comment('old-print', first_page, [0, 0, 1, 1])['receipt']
        revised = self.issue(1, [{'op': 'edit', 'card_id': 'A', 'text': '前台问路'}])
        second_page = revised['pages'][0]['page_id']
        second_receipt = self.comment('new-print', second_page, [0, 0, 1, 1])['receipt']
        one, two = self.get('/reviews')['items']
        self.post(f"/reviews/{one['item_id']}/resolve", {'conclusion': '早版可读'}, 200)
        self.register_shift()
        sealed = self.post('/handovers', {'shift_id': 'shift-one'})
        self.assertEqual([e['item_id'] for e in sealed['entries']], [one['item_id'], two['item_id']])
        self.assertEqual([e['receipt_id'] for e in sealed['entries']],
                         [first_receipt['receipt_id'], second_receipt['receipt_id']])
        self.assertEqual([(e['request_id'], e['page_id'], e['printed_text'], e['status']) for e in sealed['entries']],
                         [('old-print', first_page, '问路', 'resolved'),
                          ('new-print', second_page, '前台问路', 'pending')])

    def test_v8_shift_scope_uses_time_boundaries_and_diagram_membership(self):
        edition = self.pair()
        page_id = edition['pages'][0]['page_id']
        other = self.publish([page('one', [placement('A', [0, 0, 1, 1])])], [add('A', '另一图解')], diagram='other')
        other_page = other['pages'][0]['page_id']
        for now, request_id in [(99, 'before'), (100, 'start'), (199, 'last'), (200, 'end')]:
            self.now = now
            self.comment(request_id, page_id, [0, 0, 1, 1])
        self.now = 100
        self.comment('other-diagram', other_page, [0, 0, 1, 1], diagram='other')
        self.register_shift(start=100, end=200)
        sealed = self.post('/handovers', {'shift_id': 'shift-one'})
        self.assertEqual([(e['request_id'], e['signed_at']) for e in sealed['entries']], [('start', 100), ('last', 199)])
        self.assertEqual(sealed['outstanding_item_ids'], [e['item_id'] for e in sealed['entries']])
        self.assertEqual(len(self.get('/reviews')['items']), 5)

    def test_v8_resolve_conflict_and_unknown_ids(self):
        issued = self.pair()
        self.comment('work', issued['pages'][0]['page_id'], [0, 0, 1, 1])
        item, = self.get('/reviews')['items']
        path = f"/reviews/{item['item_id']}/resolve"
        body = {'conclusion': '结论一'}
        first = self.post(path, body, 200)
        self.assertEqual(self.post(path, body, 200), first)
        self.assertEqual(self.post(path, {'conclusion': '结论二'}, 409)['error'], 'conclusion_conflict')
        self.assertEqual(self.post('/reviews/999/resolve', body, 404)['error'], 'review_not_found')
        self.assertEqual(self.post('/handovers', {'shift_id': 'missing'}, 404)['error'], 'shift_not_found')
        self.assertEqual(self.get('/handovers/999', 404)['error'], 'handover_not_found')
        self.assertEqual(self.get('/reviews')['items'], [first])

    def test_source_mismatch_prevents_sealing_any_record(self):
        issued = self.pair()
        source = issued['pages'][0]['page_id']
        receipt = self.comment('source-check', source, [1, 0, 2, 2])['receipt']
        self.register_shift()
        broken_members = [dict(member) for member in receipt['members']]
        broken_members[1]['text'] = '未曾印出'
        with self.db() as db:
            db.execute('UPDATE receipts SET members = ? WHERE receipt_id = ?',
                       (json.dumps(broken_members), receipt['receipt_id']))
        result = self.post('/handovers', {'shift_id': 'shift-one'}, 409)
        self.assertEqual(result['error'], 'provenance_mismatch')
        self.assertEqual(self.get('/handovers/1', 404)['error'], 'handover_not_found')
        self.assertEqual([item['card_id'] for item in self.get('/reviews')['items']], ['A', 'B'])
