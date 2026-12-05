from app.intake.database import initialize_store
from tests.support import WorkshopCase, add, page, placement


class PublicationTests(WorkshopCase):
    def test_v1_frozen_page_preview_order_and_restart(self):
        layout = [page('z-front', [placement('B', [2, 0, 2, 2]), placement('A', [0, 0, 2, 2])]),
                  page('a-back', [])]
        draft = self.draft(layout)
        self.assertEqual([entry['page_key'] for entry in draft['pages']], ['z-front', 'a-back'])
        self.assertEqual(draft['pages'][0]['cards'], [
            {'card_id': 'B', 'page_order': 1, 'rect': {'left': 2, 'top': 0, 'right': 4, 'bottom': 2}},
            {'card_id': 'A', 'page_order': 2, 'rect': {'left': 0, 'top': 0, 'right': 2, 'bottom': 2}},
        ])
        issued = self.issue(draft['revision'], [add('A', '向右'), add('B', '入口')])
        self.assertEqual([(p['page_key'], p['page_order']) for p in issued['pages']], [('z-front', 1), ('a-back', 2)])
        page_id = issued['pages'][0]['page_id']
        self.restart()
        frozen = self.get(f'/pages/{page_id}')
        self.assertEqual((frozen['width'], frozen['height'], frozen['edition_id']), (6, 3, issued['edition_id']))
        self.assertEqual(frozen['cards'], [
            {**draft['pages'][0]['cards'][0], 'text': '入口'},
            {**draft['pages'][0]['cards'][1], 'text': '向右'},
        ])
        self.assertEqual(self.get('/pages/999', 404)['error'], 'page_not_found')

    def test_v1_draft_move_and_old_page_after_edit(self):
        first = self.pair()
        old_path = f"/pages/{first['pages'][0]['page_id']}"
        old = self.get(old_path)
        draft = self.draft([page('front', [placement('A', [2, 0, 2, 2])]),
                            page('back', [placement('B', [1, 1, 2, 2])])])
        self.assertEqual([(m['card_id'], m['from']['page_key'], m['to']['page_key']) for m in draft['moves']],
                         [('A', 'front', 'front'), ('B', 'front', 'back')])
        self.assertEqual(draft['moves'][1]['to']['rect'], {'left': 1, 'top': 1, 'right': 3, 'bottom': 3})
        original_draft = self.get(f'/drafts/{self.diagram}/1')
        self.assertEqual([c['card_id'] for c in original_draft['pages'][0]['cards']], ['A', 'B'])
        second = self.issue(draft['revision'], [{'op': 'edit', 'card_id': 'B', 'text': '请稍候'}])
        self.assertEqual(second['previous_edition_id'], first['edition_id'])
        new_back = self.get(f"/pages/{second['pages'][1]['page_id']}")
        self.assertEqual([c['text'] for c in new_back['cards']], ['请稍候'])
        self.assertEqual(self.get(old_path), old)
        self.assertEqual([e['edition_id'] for e in self.get(f'/editions/{self.diagram}')['editions']],
                         [first['edition_id'], second['edition_id']])

    def test_v2_bounds_edge_rejects_whole_layout(self):
        first = self.pair(right=[4, 1, 2, 2])
        path = f"/pages/{first['pages'][0]['page_id']}"
        before = self.get(path)
        history = self.get(f'/editions/{self.diagram}')
        for rect in ([5, 1, 2, 2], [4, 2, 2, 2]):
            with self.subTest(rect=rect):
                rejected = self.post('/drafts', {'diagram_id': self.diagram, 'pages': [
                    page('front', [placement('A', [0, 0, 2, 2]), placement('B', rect)])
                ]}, 422)
                self.assertEqual(rejected['error'], 'invalid_layout')
                self.assertEqual(self.get(f'/drafts/{self.diagram}/2', 404)['error'], 'draft_not_found')
                self.assertEqual(self.issue(2, [], status=404)['error'], 'draft_not_found')
        self.assertEqual(self.get(path), before)
        self.assertEqual(self.get(f'/editions/{self.diagram}'), history)
        good = self.draft([page('front', [placement('A', [0, 0, 2, 2]), placement('B', [4, 0, 2, 3])])])
        self.assertEqual(good['revision'], 2)

    def test_v2_invalid_reference_rolls_back_formal_text_and_history(self):
        first = self.pair()
        old_path = f"/pages/{first['pages'][0]['page_id']}"
        before = self.get(old_path)
        rejected = self.issue(1, [
            {'op': 'edit', 'card_id': 'B', 'text': '未发行文字'},
            {'op': 'move', 'card_id': 'UNKNOWN', 'page_key': 'back', 'rect': [0, 0, 1, 1]},
        ], status=422)
        self.assertEqual(rejected['error'], 'invalid_change')
        self.assertEqual(len(self.get(f'/editions/{self.diagram}')['editions']), 1)
        third = self.issue(1, [{'op': 'edit', 'card_id': 'A', 'text': '到前台问路'}])
        self.assertEqual(third['previous_edition_id'], first['edition_id'])
        self.assertEqual(third['edition_id'], first['edition_id'] + 1)
        current = self.get(f"/pages/{third['pages'][0]['page_id']}")
        self.assertEqual([card['text'] for card in current['cards']], ['到前台问路', '等候'])
        self.assertEqual(self.get(old_path), before)

    def test_v1_init_preserves_user_state_and_numbering(self):
        first = self.pair()
        user_draft = self.draft([page('front', [placement('A', [1, 0, 2, 2]), placement('B', [3, 0, 2, 2])])])
        custom = self.issue(user_draft['revision'], [{'op': 'edit', 'card_id': 'A', 'text': '用户改写'}])
        page_id = custom['pages'][0]['page_id']
        receipt = self.comment('user-note', page_id, [1, 0, 1, 1])['receipt']
        item, = self.get('/reviews')['items']
        self.post(f"/reviews/{item['item_id']}/resolve", {'conclusion': '用户结论'}, 200)
        self.register_shift()
        handover = self.post('/handovers', {'shift_id': 'shift-one'})
        paths = [f'/drafts/{self.diagram}/2', f'/editions/{self.diagram}', f'/pages/{page_id}',
                 f"/pages/{first['pages'][0]['page_id']}", '/receipts/user-note', '/reviews',
                 f"/handovers/{handover['handover_id']}"]
        state = {path: self.get(path) for path in paths}
        with self.db() as db:
            initialize_store(db)
            initialize_store(db)
        self.restart()
        self.assertEqual({path: self.get(path) for path in paths}, state)
        self.assertEqual(self.comment('user-note', page_id, [1, 0, 1, 1], status=200)['receipt'], receipt)
        self.assertEqual(self.draft(user_draft['pages'])['revision'], 3)
        following = self.post('/handovers', {'shift_id': 'shift-one'})
        self.assertEqual(following['handover_id'], handover['handover_id'] + 1)
        self.assertEqual(following['entries'], handover['entries'])
