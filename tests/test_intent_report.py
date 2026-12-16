import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from prompt_intelligence import LedgerError, record
from prompt_intelligence.report import report, render


class IntentReport(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / 'review.jsonl'
        for key, text in [('I01', 'Keep the current question.'), ('I02', 'Show the receipt.')]:
            self.add('intention', intent_version=1, intent_id=key, text=text)
        self.add('verdict', stage='do', review_type='stage', decision='revise', reason='One gap.',
                 assessments={'I01': dict(status='verified', evidence_ids=['event-7'], reason='Question preserved.'),
                              'I02': dict(status='missing', evidence_ids=[], reason='No receipt visible.')})

    def add(self, kind, source='example', **kwargs):
        return record(self.path, kind, run_id='demo', source=source, **kwargs)

    def test_new_process(self):
        args = [sys.executable, '-m', 'prompt_intelligence.report', 'demo', '--ledger', str(self.path)]
        before = self.path.read_bytes()
        text = subprocess.check_output(args, text=True)
        self.assertIn('event-7', text)
        self.assertIn('No receipt visible.', text)
        self.assertEqual(json.loads(subprocess.check_output(args + ['--json'])), report(self.path, 'demo'))
        self.assertEqual(self.path.read_bytes(), before)

    def test_revision_starts_clean(self):
        self.add('intention', intent_version=2, intent_id='I01', text='Different question.')
        self.add('verdict', intent_version=1, stage='do', review_type='stage', decision='accept',
                 reason='Late old review', assessments={'I01':dict(status='verified', evidence_ids=['old'])})
        self.assertEqual(report(self.path,'demo')['intentions'], {'I01':dict(
            text='Different question.', status='unreviewed', evidence_ids=[])})

    def test_no_bare_verified(self):
        self.add('verdict', stage='do', review_type='stage', decision='accept', reason='Ok',
                 assessments={'I01':dict(status='verified')})
        self.assertIn('missing evidence', render(report(self.path, 'demo')))

    def test_distinct_hosts(self):
        self.add('intention', source='different', intent_version=1, intent_id='I01', text='Other')
        with self.assertRaises(LedgerError):
            report(self.path, 'demo')
        self.assertNotIn('Other', render(report(self.path, 'demo', 'example')))


class SchemaCompatibility(unittest.TestCase):
    def test_reads_schema_one_from_cmem_build(self):
        # Synthetic records written by CMEM Build at baf6527, before extraction.
        rows = (
            '{"at": "2026-12-15T00:00:00+00:00", "id": "i1", "intent_id": "I01", "intent_version":'
            ' 1, "run_id": "demo", "schema": 1, "source": "cmem-build", "text": "Keep the original'
            ' intent.", "type": "intention"}\n'
            '{"assessments": {"I01": {"evidence_ids": ["e1"], "status": "verified"}}, "at": '
            '"2026-12-15T00:01:00+00:00", "decision": "accept", "id": "v1", "reason": '
            '"Confirmed.", "review_type": "stage", "run_id": "demo", "schema": 1, "source": '
            '"cmem-build", "stage": "do", "type": "verdict"}\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'old.jsonl'
            path.write_text(rows, encoding='utf-8')
            item = report(path, 'demo')['intentions']['I01']
            self.assertEqual(item['text'], 'Keep the original intent.')
            self.assertEqual(item['status'], 'verified')
            self.assertEqual(item['evidence_ids'], ['e1'])
