from tests.support import WorkshopCase


class CommentTests(WorkshopCase):
    def test_v3_positive_area_and_original_page_order(self):
        issued = self.pair(order=('B', 'A'))
        page_id = issued['pages'][0]['page_id']
        receipt = self.comment('pair', page_id, [1, 0, 2, 2])['receipt']
        expected = [
            {'card_id': 'B', 'page_order': 1, 'text': '等候'},
            {'card_id': 'A', 'page_order': 2, 'text': '问路'},
        ]
        self.assertEqual(receipt['members'], expected)
        self.assertEqual(receipt['page_id'], page_id)
        queue = self.get('/reviews?request_id=pair')['items']
        self.assertEqual([(item['card_id'], item['page_order'], item['page_id']) for item in queue],
                         [('B', 1, page_id), ('A', 2, page_id)])
        self.assertTrue(all(item['receipt_id'] == receipt['receipt_id'] for item in queue))
        self.restart()
        self.assertEqual(self.get('/receipts/pair'), receipt)
        equivalent = {'left': 1, 'top': 0, 'right': 3, 'bottom': 2}
        self.assertEqual(self.comment('pair', page_id, equivalent, status=200)['receipt'], receipt)
        self.assertEqual(self.get('/reviews')['items'], queue)

    def test_v4_line_and_corner_contact_without_side_effects(self):
        issued = self.pair(right=[3, 0, 2, 2])
        page_id = issued['pages'][0]['page_id']
        for request_id, rect in [('line', [2, 0, 1, 2]), ('corner', [2, 2, 1, 1])]:
            with self.subTest(request_id=request_id):
                result = self.comment(request_id, page_id, rect, status=422)
                self.assertEqual(result['error'], 'no_selection')
                self.assertEqual(self.get(f'/receipts/{request_id}', 404)['error'], 'receipt_not_found')
                self.assertEqual(self.comment(request_id, page_id, [1, 0, 1, 1], status=409)['error'],
                                 'request_conflict')
        self.assertEqual(self.get('/reviews')['items'], [])
        receipt = self.comment('inside', page_id, [1, 0, 1, 1])['receipt']
        self.assertEqual([member['card_id'] for member in receipt['members']], ['A'])

    def test_v3_independent_requests_for_one_card(self):
        issued = self.pair()
        page_id = issued['pages'][0]['page_id']
        first = self.comment('one', page_id, [0, 0, 1, 1])['receipt']
        second = self.comment('two', page_id, [0, 0, 1, 1])['receipt']
        one, two = self.get('/reviews')['items']
        self.assertEqual([item['card_id'] for item in [one, two]], ['A', 'A'])
        self.assertEqual([item['request_id'] for item in [one, two]], ['one', 'two'])
        self.assertEqual([item['receipt_id'] for item in [one, two]], [first['receipt_id'], second['receipt_id']])
        self.assertNotEqual(one['item_id'], two['item_id'])
        self.post(f"/reviews/{two['item_id']}/resolve", {'conclusion': '第二处确认'}, 200)
        self.assertEqual([item['item_id'] for item in self.get('/reviews/outstanding')['items']], [one['item_id']])

    def test_rejects_malformed_input_and_another_diagrams_page(self):
        issued = self.pair()
        page_id = issued['pages'][0]['page_id']
        result = self.comment('fixable', page_id, [0, 0, 1, 1], status=422, diagram='other')
        self.assertEqual(result['error'], 'page_diagram_mismatch')
        self.assertEqual(self.comment('missing', 999, [0, 0, 1, 1], status=404)['error'], 'page_not_found')
        for rect in ([True, 0, 1, 1], [0, 0, 0, 1], {'left': 0, 'right': 1}):
            self.assertEqual(self.comment('fixable', page_id, rect, status=422)['error'], 'invalid_input')
        self.assertEqual(self.get('/reviews')['items'], [])
        self.assertEqual(self.comment('fixable', page_id, [0, 0, 1, 1])['receipt']['request_id'], 'fixable')
