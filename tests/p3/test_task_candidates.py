import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from callops.processing.fake_worker import FakeWorker
from tests.support import ProductCase


class TaskCandidateTests(ProductCase):
    def start_analysis(self, transport=None):
        recording = self.ingest()
        self.service.classify(recording, 'BUSINESS_APPROVED')
        worker = FakeWorker(transport or self.http, self.tokens['one'],
                            Path(self.temp.name) / 'worker', lambda: self.now)
        transcript = worker.once(transcript_text='검토한 견적서를 보내겠습니다.')['artifact_id']
        return recording, transcript, worker

    def candidate(self, **fields):
        return {'title': '가상 견적서 <전달>', 'due_at': None, 'segment_ids': [1]} | fields

    def rows(self, recording):
        with self.service.transaction() as conn:
            return conn.execute('SELECT * FROM callops.task_candidates WHERE recording_id=%s ORDER BY title',
                                (recording,)).fetchall()

    def review(self, recording):
        return f'/recordings/{recording}/task-candidates'

    def approval(self, csrf, candidate, **fields):
        return {'csrf': csrf, 'candidate_id': str(candidate['id']), 'revision': candidate['revision'],
                'action': 'approve', 'title': candidate['title'], 'due': ''} | fields

    def tasks(self):
        return self.http('GET', '/api/tasks').json()['tasks']

    def detail_card(self, recording):
        response = self.http('GET', f'/recordings/{recording}')
        self.assertEqual(response.status_code, 200)
        card = re.search(r'<section class="card">(?:(?!</section>).)*<h2>할 일 후보</h2>.*?</section>',
                         response.text, re.S)
        self.assertIsNotNone(card)
        return card.group()

    def test_detail_previews_pending_tasks_and_reflects_review(self):
        recording, _, worker = self.start_analysis()
        combined = self.candidate(title='시각 있는 견적', due_at='2030-01-03T18:30:00+00:00')
        date_only = self.candidate(title='날짜만 있는 견적', due_at='2030-01-05')
        untimed = self.candidate(title='기한 없는 견적')
        event = {'title': '가상 방문', 'start': '2030-01-03T14:00:00+09:00',
                 'time_hint': '1월 3일 오후 2시', 'confirmed': True, 'segment_ids': [1]}
        csrf = self.login()
        empty = '승인 대기 중인 할 일 후보가 없습니다.'
        self.assertNotIn(empty, self.detail_card(recording))
        self.assertIn('data-processing-pending', self.http('GET', f'/recordings/{recording}').text)
        self.assertTrue(worker.once(tasks=[combined, date_only, untimed], events=[event])['accepted'])
        path = self.review(recording)
        review = self.http('GET', path)
        self.assertEqual(review.status_code, 200)
        positions = [review.text.index(proposal['title']) for proposal in (combined, date_only, untimed)]
        self.assertEqual(positions, sorted(positions))
        before = self.rows(recording)
        first, second, third = sorted(before, key=lambda row: row['position'])
        card = self.detail_card(recording)
        self.assertIn('승인 대기</span>', card)
        self.assertRegex(card, r'시각 있는 견적[^<]*1월 4일[^<]*03:30[^<]*외 2건</p>')
        self.assertNotIn(date_only['title'], card)
        self.assertNotIn(untimed['title'], card)
        self.assertTrue(all(row['status'] == 'PENDING' for row in before))
        self.assertEqual(self.rows(recording), before)
        self.assertEqual(self.tasks(), [])

        with self.service.transaction() as conn:
            schedule, = conn.execute('SELECT id,revision FROM callops.schedule_candidates WHERE recording_id=%s',
                                     (recording,)).fetchall()
        self.assertEqual(self.http('POST', f"/recordings/{recording}/schedule/{schedule['id']}",
                                   data={'csrf': csrf, 'revision': schedule['revision'],
                                         'action': 'approve'}).status_code, 303)
        self.assertEqual(self.detail_card(recording), card)
        self.assertEqual(self.rows(recording), before)
        self.assertEqual(self.tasks(), [])

        approval = self.approval(csrf, first, due='2030-01-04T03:30')
        self.assertEqual(self.http('POST', path, data=approval).status_code, 303)
        task, = self.tasks()
        self.assertEqual(task['id'], str(first['id']))
        self.assertIn(first['title'], self.http('GET', '/tasks').text)
        card = self.detail_card(recording)
        self.assertNotIn(first['title'], card)
        self.assertRegex(card, r'날짜만 있는 견적[^<]*1월 5일[^<:]*외 1건</p>')
        self.assertEqual(self.http('POST', path, data=self.approval(csrf, second, action='reject')).status_code, 303)
        card = self.detail_card(recording)
        self.assertNotIn(second['title'], card)
        self.assertIn('승인 대기</span>', card)
        self.assertIn('기한 없는 견적</p>', card)
        self.assertNotIn('외 1건', card)
        self.assertEqual(self.http('POST', path, data=self.approval(csrf, third, action='reject')).status_code, 303)
        card = self.detail_card(recording)
        self.assertNotIn('승인 대기</span>', card)
        self.assertIn(empty, card)
        self.assertIn(f'href="{path}">할 일 후보 검토</a>', card)

    def test_detail_excludes_expired_replaced_and_missing_evidence(self):
        recording, transcript, worker = self.start_analysis()
        old_title, expired_title, new_title = '이전 분석 후보', '기한 만료 후보', '새 분석 후보'
        self.assertTrue(worker.once(tasks=[self.candidate(title=old_title),
                                           self.candidate(title=expired_title)])['accepted'])
        self.login()
        with self.service.transaction() as conn:
            conn.execute('UPDATE callops.task_candidates SET expires_at=%s WHERE recording_id=%s AND title=%s',
                         (self.now, recording, expired_title))
            conn.execute('''INSERT INTO callops.jobs (id,recording_id,stage,input_artifact_id,pipeline_version,retry_at)
                VALUES (%s,%s,'ANALYSIS',%s,2,%s)''', (uuid4(), recording, transcript, self.now))
        card = self.detail_card(recording)
        self.assertIn(old_title, card)
        self.assertNotIn(expired_title, card)
        self.assertNotIn('외 1건', card)
        self.assertTrue(worker.once(tasks=[self.candidate(title=new_title)])['accepted'])
        card = self.detail_card(recording)
        self.assertIn(new_title, card)
        self.assertNotIn(old_title, card)
        self.assertNotIn('외 1건', card)
        self.service.safe_path('artifacts', transcript).unlink()
        card = self.detail_card(recording)
        self.assertNotIn(new_title, card)
        self.assertNotIn('승인 대기</span>', card)

    def test_date_only_deadline_reaches_the_task_list(self):
        recording, _, worker = self.start_analysis()
        self.assertTrue(worker.once(tasks=[self.candidate(due_at='2030-01-04')])['accepted'])
        candidate, = self.rows(recording)
        path = self.review(recording)
        csrf = self.login()
        self.assertIn('name="due_date" value="2030-01-04"', self.http('GET', path).text)
        approval = self.approval(csrf, candidate, due_date='2030-01-04', due_time='')
        self.assertEqual(self.http('POST', path, data=approval).status_code, 303)
        task, = self.tasks()
        self.assertEqual((task['due_date'], task['due_at'], task['status']), ('2030-01-04', None, 'OPEN'))
        self.assertIn('1월 4일 금요일까지', self.http('GET', '/tasks').text)

    def test_review_concurrent_approval_reject_and_task_lifecycle(self):
        recording, transcript, worker = self.start_analysis()
        proposal = self.candidate(due_at='2030-01-03T19:00:00+09:00')
        self.assertTrue(worker.once(tasks=[proposal, self.candidate(title='취소할 후보')])['accepted'])
        candidate, rejected = self.rows(recording)
        path = self.review(recording)
        self.assertEqual(self.http('GET', path).status_code, 401)
        csrf = self.login()
        self.assertIn(f'href="{path}"', self.http('GET', f'/recordings/{recording}').text)
        evidence = f'/recordings/{recording}/transcripts/{transcript}'
        page = self.http('GET', path)
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'href="{evidence}#segment-1"', page.text)
        self.assertIn('가상 견적서 &lt;전달&gt;', page.text)
        self.assertIn('검토한 견적서를 보내겠습니다.', self.http('GET', evidence).text)
        self.assertEqual(self.tasks(), [])

        approval = self.approval(csrf, candidate, title='검토한 견적서 발송')
        self.assertEqual(self.http('POST', path, data=approval | {'csrf': ''}).status_code, 403)
        self.assertEqual(self.http('POST', path, data=approval | {'revision': 99}).status_code, 409)
        self.assertEqual(self.http('POST', path, data=approval | {'due': '2030-02-30T09:00'}).status_code, 409)
        other = self.ingest()
        self.service.classify(other, 'BUSINESS_APPROVED')
        self.assertEqual(self.http('POST', self.review(other), data=approval).status_code, 409)
        barrier = Barrier(2)

        def approve():
            barrier.wait(timeout=10)
            return self.http('POST', path, data=approval)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = (pool.submit(approve), pool.submit(approve))
            self.assertEqual([future.result(timeout=15).status_code for future in results], [303, 303])
        task, = self.tasks()
        self.assertEqual((task['id'], task['title'], task['due_at'], task['status']),
                         (str(candidate['id']), approval['title'], None, 'OPEN'))
        self.assertIn(f'href="{evidence}#segment-1"', self.http('GET', '/tasks').text)
        self.assertEqual(self.http('POST', path, data=approval | {'title': '충돌한 승인 제목'}).status_code, 409)
        self.assertEqual(self.http('POST', path, data=approval | {'action': 'reject'}).status_code, 409)
        reject = self.approval(csrf, rejected, action='reject')
        self.assertEqual(self.http('POST', path, data=reject).status_code, 303)
        self.assertEqual(self.http('POST', path, data=reject | {'action': 'approve'}).status_code, 409)

        item = f'/tasks/{task["id"]}'
        change = {'csrf': csrf, 'revision': task['revision']}
        edit = change | {'action': 'edit', 'title': '사용자 수정', 'due': '2030-01-01T08:00'}
        self.assertEqual(self.http('POST', item, data=edit).status_code, 303)
        self.assertEqual(self.http('POST', item, data=edit).status_code, 409)
        self.assertIn(edit['title'], self.http('GET', '/tasks?overdue=1').text)
        for revision, action, status in [(2, 'complete', 'DONE'), (3, 'reopen', 'OPEN'),
                                         (4, 'cancel', 'CANCELLED')]:
            self.assertEqual(self.http('POST', item, data=change | {'action': action, 'revision': revision}).status_code, 303)
            current, = self.tasks()
            self.assertEqual((current['status'], current['title']), (status, edit['title']))
        approved = next(row for row in self.rows(recording) if row['id'] == candidate['id'])
        self.assertEqual((approved['title'], approved['due_at']), (approval['title'], None))

    def test_invalid_evidence_rejects_whole_analysis_result(self):
        errors = []

        def transport(method, path, **kwargs):
            response = self.http(method, path, **kwargs)
            if path.endswith('/result') and response.status_code != 200:
                errors.append((response.status_code, response.json()['error']))
            return response

        recording, _, worker = self.start_analysis(transport)
        with self.assertRaises(RuntimeError):
            worker.once(tasks=[self.candidate(), self.candidate(segment_ids=[2])])
        self.assertEqual(errors, [(409, 'INVALID_RESULT')])
        self.assertEqual(self.rows(recording), [])

    def test_expiry_retains_task_and_private_transition_removes_it(self):
        recording, transcript, worker = self.start_analysis()
        worker.once(tasks=[self.candidate(title='첫 번째 견적'), self.candidate(title='후속 견적')])
        approved, pending = self.rows(recording)
        csrf = self.login()
        path = self.review(recording)
        self.assertEqual(self.http('POST', path, data=self.approval(csrf, approved)).status_code, 303)
        self.advance(days=90)
        csrf = self.login()
        late = self.approval(csrf, pending)
        self.assertEqual(self.http('POST', path, data=late).status_code, 409)
        page = self.http('GET', '/tasks')
        self.assertIn('근거 만료', page.text)
        self.assertNotIn(f'/recordings/{recording}/transcripts/{transcript}', page.text)
        self.service.maintain()
        self.assertEqual(self.rows(recording), [])
        self.assertEqual(self.http('POST', path, data=late).status_code, 409)
        self.assertEqual([task['id'] for task in self.tasks()], [str(approved['id'])])
        self.service.classify(recording, 'PRIVATE_EXCLUDED')
        self.assertEqual(self.tasks(), [])
        item = f'/tasks/{approved["id"]}'
        self.assertEqual(self.http('GET', item).status_code, 404)
        self.assertEqual(self.http('POST', item, data={'csrf': csrf, 'action': 'complete',
                                                      'revision': 1}).status_code, 404)

    def test_reanalysis_can_link_existing_completed_task_without_overwriting(self):
        recording, transcript, worker = self.start_analysis()
        worker.once(tasks=[self.candidate()])
        original, = self.rows(recording)
        csrf = self.login()
        path = self.review(recording)
        self.assertEqual(self.http('POST', path, data=self.approval(csrf, original)).status_code, 303)
        task, = self.tasks()
        item = f'/tasks/{task["id"]}'
        edit = {'csrf': csrf, 'revision': 1, 'action': 'edit', 'title': '내가 확정한 제목', 'due': ''}
        self.assertEqual(self.http('POST', item, data=edit).status_code, 303)
        self.assertEqual(self.http('POST', item, data=edit | {'action': 'complete', 'revision': 2}).status_code, 303)
        output_version = self.row(recording)['output_decision_version']
        with self.service.transaction() as conn:
            conn.execute('''INSERT INTO callops.jobs (id,recording_id,stage,input_artifact_id,pipeline_version,retry_at)
                VALUES (%s,%s,'ANALYSIS',%s,2,%s)''', (uuid4(), recording, transcript, self.now))
        worker.once(tasks=[self.candidate(title='후속 분석이 제안한 제목')])
        self.assertIn('후속 분석이 제안한 제목', self.detail_card(recording))
        _, followup = self.rows(recording)
        new = self.approval(csrf, followup)
        self.assertEqual(self.http('POST', path, data=new).status_code, 409)
        link = new | {'action': 'link', 'task_id': task['id'], 'output_version': output_version}
        response = self.http('POST', path, data=link)
        self.assertEqual((response.status_code, response.headers.get('location')), (303, item))
        card = self.detail_card(recording)
        self.assertNotIn('후속 분석이 제안한 제목', card)
        self.assertNotIn('승인 대기</span>', card)
        current, = self.tasks()
        self.assertEqual((current['id'], current['title'], current['status'], current['revision']),
                         (task['id'], edit['title'], 'DONE', 3))
