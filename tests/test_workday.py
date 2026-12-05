import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import run_workday


class WorkdayTests(unittest.TestCase):
    def test_public_http_workday_reaches_actual_targets_and_preserves_book(self):
        with TemporaryDirectory(prefix='workshop-workday-test-') as directory:
            evidence = run_workday(Path(directory) / 'workshop.sqlite3')
        self.assertEqual(evidence['actual'], [['B', '等候'], ['A', '问路']])
        self.assertEqual(evidence['downstream_actual']['review_targets'], ['B', 'A'])
        self.assertEqual(evidence['downstream_actual']['sealed_entries'], [
            ['A', '问路', 'resolved'], ['B', '等候', 'pending'], ['A', '问路', 'pending'],
        ])
        self.assertEqual(evidence['downstream_actual']['pending_after_resume'], ['A'])
        self.assertTrue(evidence['downstream_actual']['sealed_record_preserved'])
