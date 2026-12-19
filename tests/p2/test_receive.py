from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

import psycopg

from callops.calls.receive import galaxy_metadata, receive_completed
from tests.support import ProductCase


class GalaxyFilenameTests(TestCase):
    def test_names_numbers_and_unrecognized_filenames(self):
        for stem, expected in (
            ('통화 녹음 가상_거래처_261205_123456', '가상_거래처'),
            ('통화 녹음 01000000000_261205_123456', '01000000000'),
            ('통화 녹음 가상 거래처 261205_123456', '가상 거래처'),
            ('통화 01000000000_261209_225637', '01000000000'),
            ('통화 가상_거래처 A_261210_234500', '가상_거래처 A'),
            ('통화 가상_거래처 A_20261210_234500', '가상_거래처 A'),
            ('통화 01000000000_261210_234500', '01000000000'),
            ('통화 261209_225637', None),
            ('통화 녹음 261205_123456', None),
            ('통화 녹음 20261205_261205_123456', None),
            ('통화 녹음 발신번호표시제한_261205_123456', None),
            ('통화 녹음 가상 거래처_261132_123456', None),
            ('통화 녹음 가상\n거래처_261205_123456', None),
            ('통화 녹음 ' + '가' * 101 + '_261205_123456', None),
            ('가상 거래처_261205_123456', None),
        ):
            with self.subTest(stem=stem):
                party, started = galaxy_metadata(stem)
                self.assertEqual(party, expected)
                if stem.endswith('261210_234500'):
                    self.assertEqual(started, datetime(2026, 12, 10, 23, 45))
        for stamp in ('261132_123456', '260229_123456', '20260229_123456',
                      '2026121_234500', '261210_246000', '261210_234560'):
            with self.subTest(stamp=stamp):
                self.assertEqual(galaxy_metadata(f'통화 가상 거래처_{stamp}'), (None, None))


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

    def test_galaxy_party_appears_before_classification_and_survives_receive_retry(self):
        filename = '통화 가상 거래처_20261210_234500.wav'
        completed = self.drop / filename
        data = self.wav()
        completed.write_bytes(data)
        self.now = datetime.fromtimestamp(completed.stat().st_ctime, timezone.utc)
        self.now = max(self.now, datetime(2026, 12, 10, 15, 1, tzinfo=timezone.utc))
        self.advance(seconds=11)
        with patch.object(self.service, 'ingest', side_effect=psycopg.OperationalError):
            with self.assertRaises(psycopg.OperationalError):
                receive_completed(self.service)
        self.assertFalse(completed.exists())
        self.assertEqual(receive_completed(self.service), (1, 0))
        recording = str(self.service.list_recordings(counterparty='가상 거래처')[0]['id'])
        self.recordings.append(recording)
        row = self.row(recording)
        self.assertEqual(row['call_started_at'], datetime(2026, 12, 10, 14, 45, tzinfo=timezone.utc))
        self.assertEqual(row['call_time_source'], 'GALAXY_FILENAME')
        self.assertTrue(row['call_time_trusted'])
        self.assertEqual(row['received_at'], self.now)
        self.assertEqual(self.jobs(recording), [])
        self.assertEqual(list(self.service.safe_path('sync-inbox').glob('*.counterparty')), [])
        csrf = self.login()
        for url in ('/', f'/recordings/{recording}'):
            page = self.http('GET', url).text
            self.assertIn('가상 거래처', page)
            self.assertNotIn(filename, page)
        detail = f'/recordings/{recording}'
        page = self.http('GET', detail).text
        self.assertNotIn('name="counterparty"', page)
        self.assertIn('value="2026-12-10T23:45"', page)
        response = self.http('POST', detail + '/classify', data={
            'csrf': csrf, 'decision': 'BUSINESS_APPROVED', 'call_started_at': '2026-12-05T12:34:56',
        })
        self.assertEqual(response.status_code, 302)
        duplicate = self.drop / '통화 녹음 다른 이름_261205_123456.wav'
        duplicate.write_bytes(data)
        self.now = datetime.fromtimestamp(duplicate.stat().st_ctime, timezone.utc)
        self.advance(seconds=11)
        self.assertEqual(receive_completed(self.service), (1, 0))
        self.assertEqual(self.row(recording)['counterparty'], '가상 거래처')
        self.assertEqual(self.row(recording)['call_started_at'], datetime(2026, 12, 5, 3, 34, 56, tzinfo=timezone.utc))
        self.assertEqual(self.row(recording)['call_time_source'], 'USER_CONFIRMED')
        self.assertTrue(self.row(recording)['call_time_trusted'])
        self.assertEqual([job['stage'] for job in self.jobs(recording)], ['STT'])
        self.assertEqual(self.service.list_recordings(counterparty='다른 이름'), [])

    def test_invalid_timestamp_and_legacy_metadata_do_not_prevent_receipt(self):
        invalid = self.drop / '통화 01000000000_261210_250000.wav'
        invalid.write_bytes(self.wav())
        inbox = self.service.safe_path('sync-inbox')
        name = 'sftp-' + 'b' * 32 + '.wav'
        (inbox / name).write_bytes(self.wav())
        (inbox / (name + '.counterparty')).write_text('이전 가상 상대', encoding='utf-8')
        self.now = datetime.fromtimestamp(invalid.stat().st_ctime + 11, timezone.utc)
        self.assertEqual(receive_completed(self.service), (2, 0))
        with self.service.transaction() as conn:
            rows = conn.execute('''SELECT r.* FROM callops.recordings r JOIN callops.receipts s
                ON s.recording_id=r.id WHERE s.source_name=%s OR r.received_at=%s''',
                                (name, self.now)).fetchall()
        self.recordings.extend(str(row['id']) for row in rows)
        self.assertCountEqual([row['counterparty'] for row in rows], [None, '이전 가상 상대'])
        self.assertTrue(all(row['call_started_at'] is None for row in rows))
