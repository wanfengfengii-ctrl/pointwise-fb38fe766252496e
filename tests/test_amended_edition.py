from tests.support import WorkshopCase, add, page, placement


class AmendedEditionTests(WorkshopCase):
    def test_v5_uses_both_original_cards_after_same_text_replacement(self):
        old = self.pair()
        old_page_id = old['pages'][0]['page_id']
        before = self.get(f'/pages/{old_page_id}')
        new = self.replace_position()
        replacement = self.get(f"/pages/{new['pages'][0]['page_id']}")
        self.assertEqual([(card['card_id'], card['text']) for card in replacement['cards']],
                         [('A', '问路'), ('D', '等候')])
        self.assertEqual(replacement['cards'][1]['rect'], before['cards'][1]['rect'])
        moved = self.get(f"/pages/{new['pages'][1]['page_id']}")
        self.assertEqual([card['card_id'] for card in moved['cards']], ['B'])
        receipt = self.comment('cross-page', old_page_id, [1, 0, 2, 2])['receipt']
        self.assertEqual([member['card_id'] for member in receipt['members']], ['A', 'B'])
        self.assertEqual(receipt['accepted_edition_id'], new['edition_id'])
        self.assertEqual(receipt['page_id'], old_page_id)
        self.assertEqual([(item['card_id'], item['page_id']) for item in self.get('/reviews')['items']],
                         [('A', old_page_id), ('B', old_page_id)])
        self.assertEqual(self.get(f'/pages/{old_page_id}'), before)

    def test_v5_edited_original_keeps_printed_wording(self):
        old = self.pair()
        old_page_id = old['pages'][0]['page_id']
        new = self.replace_position(edit=True)
        moved = self.get(f"/pages/{new['pages'][1]['page_id']}")
        self.assertEqual([(card['card_id'], card['text']) for card in moved['cards']], [('B', '沿蓝线等候')])
        receipt = self.comment('original-words', old_page_id, [1, 0, 2, 2])['receipt']
        self.assertEqual([(m['card_id'], m['text']) for m in receipt['members']], [('A', '问路'), ('B', '等候')])

    def test_v6_withdrawal_first_prevents_any_partial_acceptance(self):
        old = self.pair()
        old_page_id = old['pages'][0]['page_id']
        self.comment('prior', old_page_id, [0, 0, 1, 1])
        original_queue = self.get('/reviews')['items']
        withdrawn = self.publish([page('front', [placement('A', [0, 0, 2, 2]), placement('D', [2, 0, 2, 2])])],
                                 [{'op': 'withdraw', 'card_id': 'B'}, add('D', '等候')])
        self.assertEqual(withdrawn['previous_edition_id'], old['edition_id'])
        result = self.comment('withdrawal-first', old_page_id, [1, 0, 2, 2], status=409)
        self.assertEqual(result['error'], 'reselect')
        self.assertEqual(self.get('/receipts/withdrawal-first', 404)['error'], 'receipt_not_found')
        self.assertEqual(self.get('/reviews')['items'], original_queue)
        self.assertEqual(self.comment('withdrawal-first', old_page_id, [0, 0, 1, 1], status=409)['error'],
                         'request_conflict')
        self.assertEqual([card['card_id'] for card in self.get(f'/pages/{old_page_id}')['cards']], ['A', 'B'])

    def test_withdrawn_identity_cannot_be_reintroduced(self):
        self.pair()
        withdrawn = self.withdraw_b()
        draft = self.draft([page('front', [placement('A', [0, 0, 2, 2]), placement('B', [2, 0, 2, 2])])])
        rejected = self.issue(draft['revision'], [add('B', '等候')], status=422)
        self.assertEqual(rejected['error'], 'invalid_change')
        self.assertEqual(self.get(f'/editions/{self.diagram}')['editions'][-1]['edition_id'], withdrawn['edition_id'])
