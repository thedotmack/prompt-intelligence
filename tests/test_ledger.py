import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import prompt_intelligence as pi  # noqa: E402


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / 'nested' / 'ledger.jsonl'

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_and_query_round_trip(self):
        pi.record(self.ledger, 'intention', source='host', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        row = pi.record(self.ledger, 'verdict', source='host', run_id='r1', stage='do', review_type='stage',
                        decision='accept', reason='Tests pass.', assessments={'I01': {'status': 'verified'}})
        pi.record(self.ledger, 'verdict', source='host', run_id='r2', stage='do', review_type='live',
                  decision='observe', reason='Aligned.', assessments={})
        self.assertEqual(row['schema'], pi.SCHEMA)
        self.assertEqual([r['id'] for r in pi.query(self.ledger, type='verdict', run_id='r1')], [row['id']])
        self.assertEqual(len(pi.query(self.ledger)), 3)
        self.assertEqual(pi.query(self.ledger, type='verdict', limit=1)[0]['run_id'], 'r2')
        self.assertEqual(pi.query(self.ledger, limit=0), [])
        self.assertEqual(pi.query(Path(self.tmp.name) / 'missing.jsonl'), [])
        if os.name == 'posix':
            self.assertEqual(self.ledger.stat().st_mode & 0o777, 0o600)

    def test_validation_rejects_bad_records_without_writing(self):
        cases = [
            ('nope', {'source': 'h', 'run_id': 'r'}, 'Unknown record type'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'intent_version': 1}, 'missing: text'),
            ('verdict', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'maybe',
                         'reason': 'x', 'assessments': {}}, 'decision must be'),
            ('intervention', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'message': 'Fix it.', 'delivery': 'email'}, 'delivery'),
            ('learning_proposal', {'source': 'h', 'run_id': 'r', 'decision': 'propose', 'reason': 'x', 'evidence_ids': ['E1'],
                                   'pattern': 'p', 'hypothesis': 'h', 'next_test': 't'}, 'proposed revision needs'),
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_id': 'v1', 'skill': 'do', 'status': 'better',
                                  'reason': 'x', 'evidence_ids': []}, 'status must be'),
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_id': [], 'skill': 'do', 'status': 'improved',
                                  'reason': 'x', 'evidence_ids': []}, 'revision_id must be a nonempty string'),
            ('revision_outcome', {'source': 'h', 'run_id': 'r', 'revision_id': 'v1', 'skill': 'do', 'status': 'improved',
                                  'reason': 'x', 'evidence_ids': [3]}, 'evidence_ids must be a list of strings'),
            ('verdict', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'accept',
                         'reason': 'x', 'assessments': []}, 'assessments must be an object'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'text': ['x'], 'intent_version': 1}, 'text must be nonempty text'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'text': 'x', 'intent_version': {}}, 'positive integer'),
            ('verdict', {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'accept',
                         'reason': 7, 'assessments': {}}, 'reason must be nonempty text'),
            ('learning_proposal', {'source': 'h', 'run_id': 'r', 'decision': 'unchanged', 'reason': 'x', 'evidence_ids': ['E1'],
                                   'pattern': 'p', 'hypothesis': ' ', 'next_test': 't'}, 'hypothesis must be nonempty text'),
            ('skill_revision', {'source': 'h', 'run_id': 'r', 'skill': 'do', 'base_sha256': 1, 'new_sha256': 'b'}, 'base_sha256 must be'),
            ('learning_proposal', {'source': 'h', 'run_id': 'r', 'decision': 'propose', 'reason': 'x', 'evidence_ids': ['E1'], 'pattern': 'p',
                                   'hypothesis': 'h', 'next_test': 't', 'skill': 'do', 'base_sha256': True, 'new_sha256': ['b']}, 'base_sha256 must be'),
            ('intention', {'source': 'h', 'run_id': 'r', 'intent_id': 'I01', 'text': 't', 'intent_version': 1, 'id': 'x'}, 'set by the ledger'),
        ]
        for record_type, fields, message in cases:
            with self.subTest(record_type=record_type, message=message):
                with self.assertRaisesRegex(pi.LedgerError, message):
                    pi.record(self.ledger, record_type, **fields)
        self.assertFalse(self.ledger.exists())

    def test_skill_history_links_revisions_to_outcomes(self):
        common = {'source': 'h', 'reason': 'x', 'evidence_ids': ['E1'], 'pattern': 'p', 'hypothesis': 'h', 'next_test': 't'}
        pi.record(self.ledger, 'learning_proposal', run_id='r1', decision='propose', skill='do', base_sha256='a', new_sha256='b', **common)
        revision = pi.record(self.ledger, 'skill_revision', source='h', run_id='r1', skill='do', base_sha256='a', new_sha256='b')
        # Another host reuses run id r1 for a research revision; its outcome must not attach to 'do'.
        other = pi.record(self.ledger, 'skill_revision', source='other-host', run_id='r1', skill='research', base_sha256='c', new_sha256='d')
        pi.record(self.ledger, 'revision_outcome', source='h', run_id='r2', revision_id=revision['id'], skill='do',
                  status='improved', reason='Fewer revisions.', evidence_ids=['E9'])
        pi.record(self.ledger, 'revision_outcome', source='other-host', run_id='r3', revision_id=other['id'], skill='research',
                  status='regressed', reason='Unrelated.', evidence_ids=['E2'])
        history = pi.skill_history(self.ledger, 'do')
        self.assertEqual(len(history['proposals']), 1)
        self.assertEqual([r['id'] for r in history['revisions']], [revision['id']])
        self.assertEqual([(o['run_id'], o['status']) for o in history['outcomes']], [('r2', 'improved')])

    def test_record_id_writes_once_and_torn_tail_is_dropped(self):
        fields = {'source': 'h', 'run_id': 'r1', 'intent_id': 'I01', 'text': 'Ship it.', 'intent_version': 1}
        first = pi.record(self.ledger, 'intention', record_id='fixed', at='2026-12-14T00:00:00+00:00', **fields)
        again = pi.record(self.ledger, 'intention', record_id='fixed', at='2026-12-14T00:00:00+00:00', **fields)
        self.assertEqual(first, again)
        self.assertEqual(len(pi.query(self.ledger)), 1)
        with self.ledger.open('ab') as f:
            f.write(b'{"schema": 1, "id": "torn"')  # an append interrupted mid-line
        pi.record(self.ledger, 'intention', **fields)
        rows = pi.query(self.ledger)
        self.assertEqual(len(rows), 2)
        self.assertNotIn('torn', [r['id'] for r in rows])

    def test_retry_returns_the_stored_row_for_any_id(self):
        fields = {'source': 'h', 'run_id': 'r1', 'intent_id': 'I01', 'text': 'Ship it.', 'intent_version': 1}
        for record_id in ('réessai', 'ascii-id'):
            first = pi.record(self.ledger, 'intention', record_id=record_id, at='2026-12-14T00:00:00+00:00', **fields)
            again = pi.record(self.ledger, 'intention', record_id=record_id, at='2026-12-14T09:00:00+00:00', **fields)
            self.assertEqual(again, first)
        self.assertEqual(len(pi.query(self.ledger)), 2)

    def test_query_ignores_an_unfinished_last_line(self):
        row = pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        with self.ledger.open('ab') as f:
            f.write(b'{"schema": 1, "id": "half')
        self.assertEqual(pi.query(self.ledger), [row])

    @unittest.skipUnless(pi.ledger.fcntl, 'POSIX file locks')
    def test_readers_wait_for_a_writer(self):
        import threading
        pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        fd = os.open(self.ledger, os.O_RDWR)
        pi.ledger.fcntl.flock(fd, pi.ledger.fcntl.LOCK_EX)
        done = threading.Event()
        threading.Thread(target=lambda: (pi.query(self.ledger), done.set()), daemon=True).start()
        self.assertFalse(done.wait(0.3))
        pi.ledger.fcntl.flock(fd, pi.ledger.fcntl.LOCK_UN); os.close(fd)
        self.assertTrue(done.wait(5))

    def test_retry_syncs_before_acknowledging(self):
        fields = {'source': 'h', 'run_id': 'r1', 'intent_id': 'I01', 'text': 'Ship it.', 'intent_version': 1}
        real_fsync = os.fsync
        failures = [OSError('sync failed'), OSError('sync failed again')]
        def flaky(fd):
            if failures:
                raise failures.pop(0)
            return real_fsync(fd)
        with patch.object(pi.ledger.os, 'fsync', side_effect=flaky) as fsync:
            for _ in range(2):
                with self.assertRaisesRegex(OSError, 'sync failed'):
                    pi.record(self.ledger, 'intention', record_id='queued-1', **fields)
            row = pi.record(self.ledger, 'intention', record_id='queued-1', **fields)
            self.assertEqual(fsync.call_count, 3)
        self.assertEqual([r['id'] for r in pi.query(self.ledger)], [row['id']])

    def test_windows_lock_is_taken_and_released(self):
        calls = []
        class FakeMsvcrt:
            LK_NBLCK, LK_UNLCK = 'lock', 'unlock'
            @staticmethod
            def locking(fd, mode, size):
                calls.append(mode)
        with patch.object(pi.ledger, 'fcntl', None), patch.object(pi.ledger, 'msvcrt', FakeMsvcrt):
            pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
            self.assertEqual(len(pi.query(self.ledger)), 1)
        self.assertEqual(calls, ['lock', 'unlock', 'lock', 'unlock'])
        # The lock is an OS byte-range lock on an ordinary file, so a dead process leaves nothing to clean up.
        self.assertTrue(Path(str(self.ledger) + '.lock').exists())

    def test_validation_rejects_what_cannot_be_written_as_strict_utf8_json(self):
        cases = [({'reason': 'bad \ud800 text', 'assessments': {}}, 'UTF-8|surrogate|encode'),
                 ({'reason': 'ok', 'assessments': {'I01': {'score': float('nan')}}}, 'JSON'),
                 ({'reason': 'ok', 'assessments': {'I01': {'score': float('inf')}}}, 'JSON')]
        for extra, message in cases:
            fields = {'source': 'h', 'run_id': 'r', 'stage': 'do', 'review_type': 'stage', 'decision': 'accept', **extra}
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(pi.LedgerError, message):
                    pi.validate('verdict', fields)
                with self.assertRaisesRegex(pi.LedgerError, message):
                    pi.record(self.ledger, 'verdict', **fields)
        self.assertFalse(self.ledger.exists() and self.ledger.read_text())

    def test_short_writes_complete_the_line(self):
        real_write = os.write
        with patch.object(pi.ledger.os, 'write', side_effect=lambda fd, data: real_write(fd, bytes(data[:1]))):
            row = pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        self.assertEqual(pi.query(self.ledger), [row])

    @unittest.skipUnless(os.name == 'posix', 'POSIX file modes')
    def test_existing_ledger_is_made_private(self):
        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_text('')
        self.ledger.chmod(0o644)
        pi.record(self.ledger, 'intention', source='h', run_id='r1', intent_id='I01', text='Ship it.', intent_version=1)
        self.assertEqual(self.ledger.stat().st_mode & 0o777, 0o600)

    def test_cli_record_query_and_skill_path(self):
        env = {**os.environ, 'PYTHONPATH': str(ROOT)}
        cli = [sys.executable, '-m', 'prompt_intelligence', '--ledger', str(self.ledger)]
        body = json.dumps({'source': 'cli', 'run_id': 'r1', 'stage': 'do', 'message': 'Run the tests.', 'delivery': 'sent'})
        p = subprocess.run(cli + ['record', 'intervention', '--input', '-'], input=body, capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = subprocess.run(cli + ['query', '--type', 'intervention'], capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(json.loads(p.stdout)[0]['message'], 'Run the tests.')
        p = subprocess.run(cli + ['record', 'intervention', '--input', '-'], input='[]', capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(p.returncode, 1)
        self.assertIn('one JSON object', p.stderr)
        p = subprocess.run(cli + ['skill-path'], capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(Path(p.stdout.strip()), pi.SKILL_PATH)
        self.assertIn('\nname: prompt-intelligence\n', pi.skill_text())

    def test_package_is_independent_of_cmem_build(self):
        for source in (ROOT / 'prompt_intelligence').glob('*.py'):
            text = source.read_text(encoding='utf-8')
            self.assertNotIn('cmem_build', text, source)
            self.assertNotIn('codex_adapter', text, source)
