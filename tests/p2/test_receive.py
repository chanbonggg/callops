from datetime import datetime, timezone
from unittest.mock import patch

import psycopg

from callops.calls.receive import receive_completed
from tests.support import ProductCase


class DirectReceiveTests(ProductCase):
    def setUp(self):
        super().setUp()
        self.drop = self.service.safe_path('sftp-drop')
        self.drop.mkdir()

    def test_completion_duplicate_and_web_status(self):
        incomplete = self.drop / 'synthetic.wav.tacitpart'
        data = self.wav()
        incomplete.write_bytes(data[:50])
        self.now = datetime.fromtimestamp(incomplete.stat().st_ctime, timezone.utc)
        self.assertEqual(receive_completed(self.service), (0, 0))
        self.assertTrue(incomplete.exists())

        incomplete.write_bytes(data)
        complete = incomplete.rename(self.drop / 'synthetic.wav')
        self.now = datetime.fromtimestamp(complete.stat().st_ctime, timezone.utc)
        self.assertEqual(receive_completed(self.service), (0, 0))
        self.advance(seconds=11)
        self.assertEqual(receive_completed(self.service), (1, 0))
        with self.service.transaction() as conn:
            rows = conn.execute("SELECT id FROM callops.recordings WHERE classification_status='PENDING'").fetchall()
        self.assertEqual(len(rows), 1)
        recording = str(rows[0]['id'])
        self.recordings.append(recording)
        self.assertEqual(self.jobs(recording), [])
        self.login()
        self.assertIn(recording, self.http('GET', '/').text)

        duplicate = self.drop / 'another-name.WAV'
        duplicate.write_bytes(data)
        self.now = datetime.fromtimestamp(duplicate.stat().st_ctime, timezone.utc)
        self.advance(seconds=11)
        self.assertEqual(receive_completed(self.service), (1, 0))
        self.assertEqual(receive_completed(self.service), (0, 0))
        with self.service.transaction() as conn:
            count = conn.execute('SELECT count(*) AS n FROM callops.receipts WHERE recording_id=%s',
                                 (recording,)).fetchone()['n']
        self.assertEqual(count, 2)

    def test_db_unavailable_invalid_and_link(self):
        completed = self.drop / 'bad.wav'
        completed.write_bytes(b'not an audio file')
        ignored = self.drop / 'unsafe.wav'
        ignored.symlink_to(completed)
        with patch.object(self.service, 'transaction', side_effect=psycopg.OperationalError):
            with self.assertRaises(psycopg.OperationalError):
                receive_completed(self.service)
        self.assertTrue(completed.is_file())

        self.assertEqual(receive_completed(self.service), (0, 1))
        self.assertEqual(receive_completed(self.service), (0, 0))
        self.assertTrue(ignored.is_symlink())
        self.assertFalse(completed.exists())
