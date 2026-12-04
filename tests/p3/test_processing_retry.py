from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import re
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from callops.processing.fake_worker import FakeWorker
from tests.support import ProductCase


EVENT = {'title': '가상 검토 일정', 'start': '2030-01-03T14:00:00+09:00',
         'end': '2030-01-03T15:00:00+09:00', 'time_hint': '', 'segment_ids': [1]}
TASK = {'title': '가상 검토 자료 보내기', 'due_at': None, 'segment_ids': [1]}


class ProcessingRetryTests(ProductCase):
    def approved_recording(self):
        recording = self.ingest()
        self.service.classify(recording, 'BUSINESS_APPROVED')
        return recording

    def worker(self):
        return FakeWorker(self.http, self.tokens['one'], Path(self.temp.name) / 'worker', lambda: self.now)

    def page(self, recording):
        response = self.http('GET', f'/recordings/{recording}')
        self.assertEqual(response.status_code, 200)
        return response.text

    def retry_path(self, recording, job):
        return f'/recordings/{recording}/retry/{job["job_id"]}'

    def exhaust(self, stage, *, check_retry_wait=None):
        for delay in (1, 5, 30, 0):
            job = self.api('claim').json()
            self.assertEqual(job['stage'], stage)
            self.assertEqual(self.api('failed', job, json={'code': 'MODEL_ERROR'}).status_code, 200)
            self.worker().clean()
            if delay == 1 and check_retry_wait:
                check_retry_wait(job)
            self.advance(minutes=delay)
        return job

    def test_processing_poll_follows_worker_and_stops_after_analysis(self):
        recording = self.ingest()
        path = f'/recordings/{recording}'
        self.assertEqual(self.http('GET', path, params={'processing_state': ''}).status_code, 401)
        self.login()
        self.assertNotIn('data-processing-pending', self.page(recording))
        self.service.classify(recording, 'BUSINESS_APPROVED')
        page = self.page(recording)
        state = re.search(r'data-processing-state="([^"]+)"', page)[1]
        self.assertIn('워커 대기', page)
        self.assertIn('data-processing-pending', page)
        self.assertIn('/task-assets/call-processing.js', page)

        def assert_refresh(label, pending=True):
            nonlocal state
            response = self.http('GET', path, params={'processing_state': state})
            self.assertEqual(response.status_code, 200)
            self.assertIn(label, response.text)
            self.assertEqual('data-processing-pending' in response.text, pending)
            state = re.search(r'data-processing-state="([^"]+)"', response.text)[1]
            unchanged = self.http('GET', path, params={'processing_state': state})
            self.assertEqual((unchanged.status_code, unchanged.content), (204, b''))

        def run_with_progress(method, worker_path, **kwargs):
            response = self.http(method, worker_path, **kwargs)
            stage_labels = {'claim': '입력 준비 중', 'start': '진행 중', 'prepared': '결과 저장 중'}
            action = worker_path.rsplit('/', 1)[-1]
            if action in stage_labels:
                assert_refresh(stage_labels[action])
            return response

        worker = FakeWorker(run_with_progress, self.tokens['one'], Path(self.temp.name) / 'worker', lambda: self.now)
        worker.once(transcript_text='가상 전사 갱신')
        assert_refresh('가상 전사 갱신')
        worker.once(summary={'text': '가상 분석 갱신', 'segment_ids': [1]}, events=[EVENT])
        assert_refresh('가상 분석 갱신', pending=False)
        self.assertIn(EVENT['title'], self.page(recording))
        self.service.classify(recording, 'PRIVATE_EXCLUDED')
        self.assertEqual(self.http('GET', path, params={'processing_state': state}).status_code, 404)

    def test_confirm_missing_call_time_reanalyzes_same_transcript(self):
        recording = self.approved_recording()
        csrf = self.login()
        path = f'/recordings/{recording}/call-time'
        self.assertIn(f'action="{path}"', self.page(recording))
        worker = self.worker()
        transcript = worker.once()['artifact_id']
        pending = EVENT | {'title': '날짜가 비어 있는 가상 회의', 'start': None, 'end': None,
                           'time_hint': '1월 3일 오후 2시부터 3시까지'}
        worker.once(events=[pending, EVENT], tasks=[TASK])
        base = f'/recordings/{recording}'
        with self.service.transaction() as conn:
            approved = conn.execute('SELECT id FROM callops.schedule_candidates WHERE recording_id=%s AND title=%s',
                                    (recording, EVENT['title'])).fetchone()['id']
        self.assertEqual(self.http('POST', f'{base}/schedule/{approved}',
                                   data={'csrf': csrf, 'action': 'approve', 'revision': '1'}).status_code, 303)
        self.assertIn(pending['time_hint'], self.page(recording))

        form = {'csrf': csrf, 'call_started_at': '2030-01-01T09:00'}
        self.assertEqual(self.http('POST', path, data=form | {'csrf': ''}).status_code, 403)
        self.assertEqual(self.http('POST', path, data=form | {'call_started_at': ''}).status_code, 409)
        self.assertFalse(self.row(recording)['call_time_trusted'])
        for _ in range(2):
            self.assertEqual(self.http('POST', path, data=form).status_code, 303)
        self.assertEqual(self.http('POST', path, data=form | {'call_started_at': '2030-01-02T09:00'}).status_code, 409)
        jobs = self.jobs(recording)
        self.assertEqual(sum(job['stage'] == 'STT' for job in jobs), 1)
        self.assertEqual(sum(job['stage'] == 'ANALYSIS' for job in jobs), 2)

        def transport(method, worker_path, **kwargs):
            response = self.http(method, worker_path, **kwargs)
            if worker_path == '/worker/claim':
                claim = response.json()
                self.assertTrue(claim['call_time_trusted'])
                self.assertEqual(claim['call_started_at'], '2030-01-01T00:00:00+00:00')
                self.assertEqual(claim['input_artifact_id'], transcript)
            return response

        dated = EVENT | {'title': '날짜를 확인한 가상 회의'}
        worker = FakeWorker(transport, self.tokens['one'], Path(self.temp.name) / 'worker', lambda: self.now)
        self.assertTrue(worker.once(events=[dated], tasks=[TASK])['accepted'])
        review = self.http('GET', base + '/schedule').text
        self.assertIn(dated['title'], review)
        self.assertIn('2030-01-03 14:00', review)
        self.assertNotIn(pending['title'], review)
        self.assertIn(f'id="candidate-{approved}"', review)
        self.assertIn('승인됨', review)
        tasks = self.http('GET', base + '/task-candidates').text
        self.assertEqual(tasks.count(f"<h2>{TASK['title']}</h2>"), 1)

    def test_analysis_retry_reuses_transcript_and_keeps_evidence(self):
        recording = self.approved_recording()
        csrf = self.login()
        initial = self.page(recording)
        self.assertIn('워커 대기', initial)
        self.assertIn('전사 완료 후 시작', initial)
        self.assertIn(f'<form method="get" action="/recordings/{recording}">', initial)
        worker = self.worker()
        transcript = worker.once(transcript_text='가상 통화의 근거 발화입니다.')['artifact_id']
        source = f'/recordings/{recording}/transcripts/{transcript}'

        def check_retry_wait(job):
            page = self.page(recording)
            self.assertIn('자동 재시도 대기', page)
            self.assertNotIn('분석 다시 시도', page)
            self.assertEqual(self.http('POST', self.retry_path(recording, job), data={'csrf': csrf}).status_code, 409)

        failed = self.exhaust('ANALYSIS', check_retry_wait=check_retry_wait)
        path = self.retry_path(recording, failed)
        detail = self.page(recording)
        self.assertIn('최종 실패', detail)
        self.assertIn('분석 다시 시도', detail)
        self.assertIn(f'action="{path}"', detail)
        self.assertNotIn('전사 다시 시도', detail)
        self.assertIn('가상 통화의 근거 발화입니다.', detail)
        self.assertIn(source + '/audio/1', detail)
        self.assertEqual(self.http('GET', source + '/audio/1').headers['content-type'], 'audio/wav')
        self.assertEqual(self.http('POST', path, data={}).status_code, 403)

        barrier = Barrier(2)

        def retry():
            barrier.wait(timeout=10)
            return self.http('POST', path, data={'csrf': csrf}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(retry), pool.submit(retry)
            self.assertEqual(sorted([first.result(timeout=15), second.result(timeout=15)]), [303, 409])
        self.assertEqual(self.http('POST', path, data={'csrf': csrf}).status_code, 409)
        stt = [job for job in self.jobs(recording) if job['stage'] == 'STT']
        self.assertEqual(len(stt), 1)
        self.assertEqual(stt[0]['status'], 'SUCCEEDED')
        analysis = [job for job in self.jobs(recording) if job['stage'] == 'ANALYSIS']
        self.assertEqual(len(analysis), 2)
        self.assertEqual({str(job['input_artifact_id']) for job in analysis}, {transcript})

        self.assertTrue(worker.once(summary={'text': '복구한 가상 요약', 'segment_ids': [1]},
                                    events=[EVENT], tasks=[TASK])['accepted'])
        detail = self.page(recording)
        self.assertIn('복구한 가상 요약', detail)
        self.assertIn(EVENT['title'], detail)
        self.assertIn(TASK['title'], self.http('GET', f'/recordings/{recording}/task-candidates').text)
        self.assertNotIn('분석 다시 시도', detail)
        self.assertEqual(self.http('POST', path, data={'csrf': csrf}).status_code, 409)
        self.assertEqual(len([job for job in self.jobs(recording) if job['stage'] == 'STT']), 1)

    def test_transcription_retry_reuses_audio_and_starts_analysis_on_success(self):
        recording = self.approved_recording()
        csrf = self.login()
        claim = self.api('claim').json()
        self.assertIn('입력 준비 중', self.page(recording))
        self.assertEqual(self.api('failed', claim, json={'code': 'MODEL_ERROR'}).status_code, 200)
        self.worker().clean()
        self.advance(minutes=1)
        for delay in (5, 30, 0):
            failed = self.api('claim').json()
            self.assertEqual(self.api('failed', failed, json={'code': 'MODEL_ERROR'}).status_code, 200)
            self.worker().clean()
            self.advance(minutes=delay)

        path = self.retry_path(recording, failed)
        self.assertIn('전사 다시 시도', self.page(recording))
        self.assertNotIn('분석 다시 시도', self.page(recording))
        self.assertEqual(self.http('POST', path, data={'csrf': csrf}).status_code, 303)
        self.assertTrue(self.worker().once(transcript_text='원음으로 복구한 전사')['accepted'])
        self.assertIn('원음으로 복구한 전사', self.page(recording))
        self.assertCountEqual([(job['stage'], job['status']) for job in self.jobs(recording)],
                              [('STT', 'FAILED_MANUAL'), ('STT', 'SUCCEEDED'), ('ANALYSIS', 'WAITING_FOR_WORKER')])

    def test_expired_audio_blocks_transcription_retry(self):
        recording = self.approved_recording()
        expiry = self.now + timedelta(days=30)
        failed = self.exhaust('STT')
        self.check_expired_retry(recording, failed, '원음 보관 기한이 지나', expiry)

    def test_expired_transcript_blocks_analysis_retry(self):
        recording = self.approved_recording()
        self.worker().once()
        expiry = self.now + timedelta(days=90)
        failed = self.exhaust('ANALYSIS')
        self.check_expired_retry(recording, failed, '전사 보관 기한이 지나', expiry)

    def check_expired_retry(self, recording, failed, message, expiry):
        path = self.retry_path(recording, failed)
        before = len(self.jobs(recording))
        self.now = expiry
        csrf = self.login()
        for _ in range(2):
            page = self.page(recording)
            self.assertIn(message, page)
            self.assertNotIn('다시 시도</button>', page)
            response = self.http('POST', path, data={'csrf': csrf})
            self.assertEqual(response.status_code, 409)
            self.assertIn(message, response.text)
            self.assertEqual(len(self.jobs(recording)), before)
            self.service.maintain()

    def test_analysis_retry_preserves_approved_schedule_and_completed_task(self):
        recording = self.approved_recording()
        worker = self.worker()
        transcript = worker.once()['artifact_id']
        worker.once(events=[EVENT], tasks=[TASK])
        with self.service.transaction() as conn:
            event, = conn.execute('SELECT * FROM callops.schedule_candidates WHERE recording_id=%s', (recording,))
            task, = conn.execute('SELECT * FROM callops.task_candidates WHERE recording_id=%s', (recording,))
        csrf = self.login()
        base = f'/recordings/{recording}'
        approval = {'csrf': csrf, 'action': 'approve', 'revision': 1}
        self.assertEqual(self.http('POST', f'{base}/schedule/{event["id"]}', data=approval).status_code, 303)
        self.assertEqual(self.http('POST', base + '/task-candidates', data=approval | {
            'candidate_id': str(task['id']), 'title': '사용자가 확정한 할 일', 'due': '2030-01-04T13:00',
        }).status_code, 303)
        self.assertEqual(self.http('POST', f'/tasks/{task["id"]}', data={
            'csrf': csrf, 'action': 'complete', 'revision': 1,
        }).status_code, 303)
        with self.service.transaction() as conn:
            schedule_id = conn.execute('SELECT logical_item_id FROM callops.schedule_candidates WHERE id=%s',
                                       (event['id'],)).fetchone()['logical_item_id']

        def approved_rows():
            with self.service.transaction() as conn:
                return (
                    conn.execute('SELECT * FROM callops.schedules WHERE id=%s', (schedule_id,)).fetchone(),
                    conn.execute('SELECT * FROM callops.tasks WHERE id=%s', (task['id'],)).fetchone(),
                    conn.execute('SELECT * FROM callops.schedule_candidates WHERE id=%s', (event['id'],)).fetchone(),
                    conn.execute('SELECT * FROM callops.task_candidates WHERE id=%s', (task['id'],)).fetchone(),
                )

        before = approved_rows()
        self.assertEqual(before[0]['title'], EVENT['title'])
        self.assertEqual((before[1]['title'], before[1]['status']), ('사용자가 확정한 할 일', 'DONE'))
        self.assertEqual([row['status'] for row in before[2:]], ['APPROVED', 'APPROVED'])
        with self.service.transaction() as conn:
            conn.execute("""INSERT INTO callops.jobs (id,recording_id,stage,input_artifact_id,pipeline_version,retry_at)
                VALUES (%s,%s,'ANALYSIS',%s,2,%s)""", (uuid4(), recording, transcript, self.now))
        failed = self.exhaust('ANALYSIS')
        self.advance(days=30)
        self.service.maintain()
        csrf = self.login()
        self.assertIn('분석 다시 시도', self.page(recording))
        self.assertEqual(self.http('GET', base + '/audio').status_code, 410)
        path = self.retry_path(recording, failed)
        self.assertEqual(self.http('POST', path, data={'csrf': csrf}).status_code, 303)
        self.assertTrue(worker.once(events=[EVENT | {'title': '다시 제안한 일정'}],
                                    tasks=[TASK | {'title': '다시 제안한 할 일'}])['accepted'])
        self.assertEqual(approved_rows(), before)
