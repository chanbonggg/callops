from concurrent.futures import ThreadPoolExecutor
import re
import threading

from callops.processing.fake_worker import FakeWorker
from tests.support import ProductCase


class NotificationTests(ProductCase):
    notification_token = 'synthetic-notification-' + 'n' * 32

    def notification_api(self, endpoint, **kwargs):
        return self.http('POST', '/notification-api/' + endpoint,
                         headers={'Authorization': 'Bearer ' + self.notification_token}, **kwargs)

    def claim(self):
        response = self.notification_api('claim')
        self.assertEqual(response.status_code, 200)
        return response.json()['notification']

    def report(self, notice, outcome):
        return self.notification_api(notice['id'] + '/result',
                                     json={'attempt_id': notice['attempt_id'], 'outcome': outcome})

    def test_concurrent_claim_retry_and_late_report(self):
        recording = self.ingest(name='SYNTHETIC-private-contact.wav')
        self.assertEqual(self.http('POST', '/notification-api/claim').status_code, 401)
        self.assertEqual(self.http('GET', '/notification-api/claim',
                                   headers={'Authorization': 'Bearer ' + self.notification_token}).status_code, 405)

        barrier = threading.Barrier(2)
        def claim_at_once():
            barrier.wait(timeout=10)
            return self.claim()

        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(lambda _: claim_at_once(), range(2)))
        self.assertEqual(sum(result is not None for result in results), 1)
        notice = next(result for result in results if result is not None)
        self.assertEqual(set(notice), {'id', 'attempt_id', 'status', 'review_path'})
        self.assertEqual(notice['status'], 'CLASSIFICATION_PENDING')
        self.assertTrue(notice['review_path'].endswith(notice['id']))
        self.assertEqual(self.report(notice, 'FAILED').status_code, 200)
        self.assertEqual(self.report(notice, 'FAILED').status_code, 200)
        self.assertIsNone(self.claim())
        self.advance(minutes=5)
        retry = self.claim()
        self.assertEqual(retry['id'], notice['id'])
        self.assertNotEqual(retry['attempt_id'], notice['attempt_id'])
        self.assertEqual(self.report(notice, 'SENT').status_code, 409)
        self.assertEqual(self.report(retry, 'UNKNOWN').status_code, 200)
        self.advance(minutes=10)
        self.assertIsNone(self.claim())
        self.assertEqual(self.jobs(recording), [])
        self.assertEqual(self.row(recording)['classification_status'], 'PENDING')

    def test_preview_login_expiration_and_approval_scope(self):
        recording = self.ingest()
        notice = self.claim()
        self.assertEqual(self.report(notice, 'SENT').status_code, 200)
        self.assertEqual(self.report(notice, 'SENT').status_code, 200)
        review = notice['review_path']
        classify = '/recordings/' + recording + '/classify'
        self.assertEqual(self.http('GET', classify).status_code, 401)
        self.assertEqual(self.http('POST', classify, headers={'Authorization': 'Bearer ' + self.notification_token},
                                   data={'decision': 'BUSINESS_APPROVED'}).status_code, 401)
        for method in ('GET', 'HEAD'):
            redirect = self.http(method, review)
            self.assertEqual((redirect.status_code, redirect.headers['location']), (303, '/login'))

        page = self.http('GET', '/login')
        csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
        result = self.http('POST', '/login', data={'csrf': csrf, 'username': 'owner', 'password': 'test-password'})
        self.assertEqual(result.headers['location'], review)
        for method in ('GET', 'HEAD'):
            result = self.http(method, review)
            self.assertEqual(result.headers['location'], '/recordings/' + recording)
        self.assertEqual(self.row(recording)['classification_status'], 'PENDING')
        self.assertEqual(self.jobs(recording), [])
        self.advance(hours=72)
        self.login()
        self.assertIn('만료', self.http('GET', review).text)
        self.assertEqual(self.row(recording)['classification_status'], 'PENDING')
        self.assertIsNone(self.claim())

    def test_missing_delivery_report_and_reminders_obey_deadlines(self):
        first_recording = self.ingest()
        missing = self.claim()
        self.advance(minutes=2)
        self.assertIsNone(self.claim())
        self.assertEqual(self.report(missing, 'UNKNOWN').status_code, 200)
        self.assertEqual(self.report(missing, 'SENT').status_code, 409)

        second_recording = self.ingest()
        sent = self.claim()
        expires_at = self.row(second_recording)['expires_at']
        self.assertEqual(self.report(sent, 'SENT').status_code, 200)
        for _ in range(2):
            self.advance(hours=23, minutes=59)
            self.assertIsNone(self.claim())
            self.advance(minutes=1)
            reminder = self.claim()
            self.assertEqual(reminder['id'], sent['id'])
            self.assertEqual(self.report(reminder, 'SENT').status_code, 200)
            self.assertEqual(self.row(second_recording)['expires_at'], expires_at)
        self.advance(hours=24)
        self.assertIsNone(self.claim())
        self.assertEqual(self.jobs(first_recording) + self.jobs(second_recording), [])

    def test_result_review_after_analysis(self):
        recording = self.ingest()
        classification = self.claim()
        self.assertEqual(self.report(classification, 'SENT').status_code, 200)
        self.service.classify(recording, 'BUSINESS_APPROVED')
        worker = FakeWorker(self.http, self.tokens['one'], self.service.settings.data_root / 'worker',
                            lambda: self.now)
        self.assertTrue(worker.once()['accepted'])
        self.assertIsNone(self.claim())
        self.assertTrue(worker.once()['accepted'])
        notice = self.claim()
        self.assertEqual(notice['status'], 'REVIEW_READY')
        self.assertEqual(self.report(notice, 'SENT').status_code, 200)
        self.assertIsNone(self.claim())
        self.login()
        for path in (classification['review_path'], notice['review_path']):
            result = self.http('GET', path)
            self.assertEqual(result.headers['location'], '/recordings/' + recording)
        self.assertEqual(self.row(recording)['classification_status'], 'BUSINESS_APPROVED')
        self.assertEqual([job['status'] for job in self.jobs(recording)], ['SUCCEEDED', 'SUCCEEDED'])
