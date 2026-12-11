import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pydantic import ValidationError

WORKER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKER_ROOT))
sys.path.insert(0, str(WORKER_ROOT.parent / "src"))

from app import analyzer
from app.evaluate_analysis import load_cases, make_transcript, score
from app.schemas import CallAnalysis, Extraction, Transcript
from app.worker_engine import analysis_payload
from callops.processing.transcript import validate_result


def transcript(*turns, call_started_at="2026-09-19T09:00:00+09:00"):
    return Transcript.model_validate_json(json.dumps({
        "call_started_at": call_started_at,
        "timezone": "Asia/Seoul",
        "segments": [
            {"segment_id": idx, "start": idx - 1, "end": idx, "speaker": speaker, "text": text}
            for idx, (speaker, text) in enumerate(turns, 1)
        ],
    }))


def event(ids, *, date="2026년 9월 22일", time="오후 3시부터 4시까지", status="confirmed"):
    return {
        "title": "테스트 프로젝트 회의", "date_text": date, "time_text": time,
        "status": status, "segment_ids": ids,
    }


def response(ids, *, events=(), tasks=(), contracts=(), reviews=(), done_reason="stop"):
    return SimpleNamespace(
        done=True, done_reason=done_reason, prompt_eval_count=100, eval_count=50,
        load_duration=1000000, total_duration=5000000,
        message=SimpleNamespace(content=json.dumps({
            "summary": {"text": "테스트 프로젝트를 논의했다.", "segment_ids": ids},
            "events": list(events), "tasks": list(tasks),
            "contract_mentions": list(contracts), "needs_review": list(reviews),
        })),
    )


T01 = ("A", "2026년 9월 22일 오후 3시부터 4시까지 테스트 프로젝트 회의를 하겠습니다.")
AGREEMENT = ("B", "네, 그 시간으로 합의합니다.")


class AnalyzerTests(unittest.TestCase):
    def test_followup_includes_old_and_new_appointment_times(self):
        changed = dict(event([1, 2], date="9월 27일", time="오전 10시"), title="시운전",
                       previous={"date_text": "9월 26일", "time_text": "오후 3시"})
        self.chat.return_value = response([1, 2], events=[changed])
        result = analyzer.analyze_transcript(transcript(
            ("A", "이미 잡은 9월 26일 오후 3시 시운전을 9월 27일 오전 10시로 옮길까요?"),
            ("B", "네, 9월 27일 오전 10시로 변경하죠."),
        )).result
        actual, = analysis_payload(result, model="test", prompt="test", elapsed=0)["events"]
        self.assertEqual(actual["previous_start"], "2026-09-26T15:00:00+09:00")
        self.assertEqual(actual["start"], "2026-09-27T10:00:00+09:00")

    def test_followup_without_old_time_stays_a_change_but_same_call_correction_does_not(self):
        cases = (
            ("지난번에 잡아 둔 시운전을 9월 27일 오전 10시로 옮길까요?", None, True),
            ("9월 26일 오후 3시 대신 9월 27일 오전 10시로 잡을까요?",
             {"date_text": "9월 26일", "time_text": "오후 3시"}, False),
        )
        for first, previous, is_followup in cases:
            with self.subTest(is_followup=is_followup):
                self.chat.return_value = response([1, 2], events=[
                    dict(event([1, 2], date="9월 27일", time="오전 10시"), previous=previous),
                ])
                result = analyzer.analyze_transcript(transcript(
                    ("A", first), ("B", "네, 9월 27일 오전 10시로 변경하죠."),
                )).result
                actual, = analysis_payload(result, model="test", prompt="test", elapsed=0)["events"]
                self.assertIs("previous_start" in actual, is_followup)
                self.assertIsNone(actual.get("previous_start"))

    def test_worker_submits_confirmed_single_time_and_date_only_deadline(self):
        turns = transcript(
            ("A", "2026년 9월 26일 토요일 오후 8시에 만나요."),
            ("B", "네. 저는 이번 주 금요일까지 메일을 보내겠습니다."),
            call_started_at="2026-09-21T09:00:00+09:00",
        )
        self.chat.return_value = response(
            [1, 2], events=[event([1, 2], date="2026년 9월 26일 토요일", time="오후 8시")],
            tasks=[{"title": "메일 보내기", "status": "confirmed", "deadline_text": "이번 주 금요일까지",
                    "assignee_segment_id": 2, "segment_ids": [2]}],
        )
        result = analyzer.analyze_transcript(turns).result
        output = analysis_payload(result, model=analyzer.MODEL_NAME, prompt=analyzer.PROMPT_VERSION, elapsed=1)
        meeting, = output["events"]
        self.assertEqual((meeting["confirmed"], meeting["start"]), (True, "2026-09-26T20:00:00+09:00"))
        self.assertNotIn("end", meeting)
        self.assertEqual(output["tasks"][0]["due_at"], "2026-09-25")
        self.assertEqual(output["needs_review"], [])

    def test_adjacent_acceptance_is_cited_for_the_responsible_speaker(self):
        self.chat.return_value = response([1, 2], tasks=[{
            "title": "통계 전달", "status": "confirmed", "deadline_text": "내일 오후 2시까지",
            "assignee_segment_id": 2, "segment_ids": [1],
        }])
        result = analyzer.analyze_transcript(transcript(
            ("A", "내일 오후 2시까지 통계를 보내 주세요."),
            ("B", "네, 제가 보내겠습니다."),
        )).result
        actual, = result.tasks
        self.assertEqual((actual.assignee, actual.segment_ids), ("B", [1, 2]))

    def test_confirmed_delivery_recovers_unambiguous_date_without_clock(self):
        self.chat.return_value = response([1, 2], tasks=[{
            "title": "도면 전달", "status": "confirmed", "deadline_text": None,
            "assignee_segment_id": 2, "segment_ids": [1, 2],
        }])
        result = analyzer.analyze_transcript(transcript(
            ("A", "9월 26일까지 도면을 보내 주세요."),
            ("B", "네, 제가 9월 26일까지 보내겠습니다."),
        )).result
        task, = analysis_payload(result, model="test", prompt="test", elapsed=0)["tasks"]
        self.assertEqual(task["due_at"], "2026-09-26")

    def test_delivery_without_an_appointment_is_removed_from_events(self):
        self.chat.return_value = response([1, 2], events=[
            dict(event([1, 2], date=None, time=None, status="proposed"), title="설치 사진 전달"),
        ], tasks=[{
            "title": "설치 사진 이메일 전달", "status": "confirmed", "deadline_text": None,
            "assignee_segment_id": 2, "segment_ids": [1, 2],
        }])
        result = analyzer.analyze_transcript(transcript(
            ("A", "설치 사진도 보내 주실래요?"),
            ("B", "네, 설치 사진은 제가 이메일로 보내겠습니다. 시각은 정하지 않겠습니다."),
        )).result
        self.assertEqual(result.events, [])
        self.assertEqual(len(result.tasks), 1)
        self.assertIsNone(result.tasks[0].due_at)

    def test_explicit_delivery_accepted_without_deadline_survives_omission(self):
        turns = (
            ("A", "검사표도 보내 주실래요?"),
            ("B", "네. 검사표는 제가 보내겠습니다. 며칠까지 보낼지는 아직 정하지 않겠습니다."),
        )
        cases = [(turns, True), ((*turns, ("A", "검사표 발송은 취소합니다.")), False)]
        for utterances, pending in cases:
            with self.subTest(pending=pending):
                self.chat.return_value = response(list(range(1, len(utterances) + 1)))
                result = analyzer.analyze_transcript(transcript(*utterances)).result
                if pending:
                    task, = result.tasks
                    self.assertEqual((task.title, task.status, task.due_at, task.segment_ids),
                                     ("검사표 전달", "confirmed", None, [1, 2]))
                else:
                    self.assertEqual(result.tasks, [])

    def test_combined_delivery_title_keeps_only_the_delivery(self):
        self.chat.return_value = response([1, 2], events=[
            dict(event([1], date="9월 26일", time="오전 10시"), title="재고 확인"),
        ], tasks=[{
            "title": "재고 확인 일정 및 목록 전달", "status": "confirmed", "deadline_text": None,
            "assignee_segment_id": 2, "segment_ids": [2],
        }])
        result = analyzer.analyze_transcript(transcript(
            ("A", "9월 26일 오전 10시에 재고를 확인하죠."),
            ("B", "네. 목록도 제가 전달하겠습니다."),
        )).result
        self.assertEqual(result.tasks[0].title, "목록 전달")

    def test_literal_date_with_repeated_clock_range_keeps_both_times(self):
        clock = "오후 세 시부터 세 시 반까지"
        date = "2026년 9월 22일 화요일"
        self.chat.return_value = response([1], events=[event([1], date=f"{date} {clock}", time=clock)])
        result = analyzer.analyze_transcript(transcript(
            ("A", f"{date} {clock} 회의를 진행합니다."),
        )).result
        actual, = result.events
        self.assertEqual(actual.start_at.isoformat(), "2026-09-22T15:00:00+09:00")
        self.assertEqual(actual.end_at.isoformat(), "2026-09-22T15:30:00+09:00")

    def test_deadline_correction_cites_dated_offer_and_responsible_acceptance(self):
        turns = (
            ("A", "9월 22일 화요일? 오후 네 시에 문서 초안 받기로 했죠."),
            ("B", "그러면 제가 화요일 네 시까지 문서 초안을 보낼까요?"),
            ("A", "한 시간만 당겨서 화요일 오후 세 시 가능해요?"),
            ("B", "세 시면 돼요. 문서 초안을 보내겠습니다."),
        )
        task = {"title": "문서 초안 전달", "status": "confirmed", "deadline_text": "화요일 오후 세 시",
                "assignee_segment_id": 3, "segment_ids": [4]}
        self.chat.return_value = response([1, 2, 3, 4], tasks=[task])
        actual, = analyzer.analyze_transcript(transcript(*turns)).result.tasks
        self.assertEqual((actual.assignee, actual.segment_ids), ("B", [1, 2, 3, 4]))
        self.assertEqual(actual.due_at.isoformat(), "2026-09-22T15:00:00+09:00")

    def test_steps_during_appointment_are_not_saved_as_a_second_commitment(self):
        clock = "오후 3시부터 4시까지"
        date = "2026년 9월 22일"
        turns = transcript(("A", f"{date} {clock} 회의로 하죠. 그때 결과를 확인해요."))
        task = {"title": "결과 확인", "status": "confirmed", "deadline_text": f"{date} {clock}",
                "assignee_segment_id": 1, "segment_ids": [1]}
        self.chat.return_value = response([1], events=[event([1])], tasks=[task])
        result = analyzer.analyze_transcript(turns).result
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.tasks, [])

    def setUp(self):
        client = patch.object(analyzer, "Client")
        self.client = client.start()
        self.addCleanup(client.stop)
        self.client.return_value.__enter__.return_value = self.client.return_value
        self.chat = self.client.return_value.chat

    def test_t01_sends_speaker_segments_and_returns_grounded_server_summary(self):
        self.chat.return_value = response([1, 2], events=[event([1, 2])])
        run = analyzer.analyze_transcript(transcript(T01, AGREEMENT))
        self.assertIsInstance(run.result, CallAnalysis)
        self.assertEqual(run.result.events[0].start_at.isoformat(), "2026-09-22T15:00:00+09:00")
        self.assertEqual(run.result.events[0].end_at.isoformat(), "2026-09-22T16:00:00+09:00")
        self.assertEqual(run.requests[0].segment_ids, (1, 2))
        self.chat.assert_called_once()
        request = self.chat.call_args.kwargs
        self.assertEqual(request["model"], "qwen3:8b")
        self.assertEqual(request["format"], Extraction.model_json_schema())
        self.assertEqual(request["options"]["temperature"], 0)
        self.assertEqual(request["options"]["num_ctx"], 8192)
        self.assertFalse(request["stream"])
        self.assertNotIn("tools", request)
        self.assertFalse(self.client.call_args.kwargs["trust_env"])
        sent = request["messages"][1]["content"]
        self.assertIn('"speaker":"A"', sent)
        self.assertIn('"segment_id":2', sent)
        self.assertIn(T01[1], sent)

        envelope = {
            "schema_version": 2,
            "synthetic": True,
            "job_id": "00000000-0000-0000-0000-000000000001",
            "attempt_id": "00000000-0000-0000-0000-000000000002",
            "input_artifact_id": "00000000-0000-0000-0000-000000000003",
            "input_artifact_version": 1,
            "input_sha256": "0" * 64,
            "events": [],
            "summary": run.result.summary.model_dump(),
        }
        self.assertEqual(validate_result(envelope, "ANALYSIS", 2), envelope)

    def test_empty_or_invalid_input_makes_no_model_call(self):
        with self.assertRaises(ValidationError):
            transcript()
        with self.assertRaises(ValidationError):
            transcript(("A", "   "))
        self.chat.assert_not_called()

    def test_invalid_json_schema_citations_and_completion_are_rejected(self):
        for result, code in (
            (response([1], done_reason="length"), "INCOMPLETE_RESPONSE"),
            (response([99]), "INVALID_EVIDENCE"),
            (response([1, 1]), "INVALID_EVIDENCE"),
            (response([1], contracts=[{"text": "가격은 삼만 원입니다.", "segment_ids": [1]}]), "UNGROUNDED_VALUE"),
            (response([1], events=[event([1], status="approved")]), "INVALID_JSON"),
        ):
            with self.subTest(code=code):
                self.chat.return_value = result
                with self.assertRaisesRegex(analyzer.AnalysisFailure, code):
                    analyzer.analyze_transcript(transcript(T01))
        for content in ('{"summary":', "{}", '{"approval_status":"APPROVED"}'):
            with self.subTest(content=content):
                self.chat.return_value = response([1])
                self.chat.return_value.message.content = content
                with self.assertRaisesRegex(analyzer.AnalysisFailure, "INVALID_JSON"):
                    analyzer.analyze_transcript(transcript(T01))

    def test_split_date_and_time_require_verbatim_values_in_cited_segments(self):
        turns = transcript(
            (None, "날짜는 9월 22일로 회의를 잡으면 좋겠어요."),
            (None, "오후  3시부터 4시까지 어떠세요?"),
            (None, "네 그때 회의하죠."),
        )
        for ids, time in (([1, 2, 3], "오후 3시부터 4시까지"), ([1, 3], "오후  3시부터 4시까지")):
            with self.subTest(ids=ids):
                self.chat.return_value = response([1, 2, 3], events=[event(ids, date="9월 22일", time=time)])
                result = analyzer.analyze_transcript(turns).result
                self.assertIsNone(result.events[0].time_text)
                self.assertEqual(result.events[0].segment_ids, ids)
                self.assertTrue(any(item.segment_ids == ids and "일정 시각" in item.reason
                                    for item in result.needs_review))

        self.chat.return_value = response([1, 2, 3], events=[
            event([1, 2, 3], date="9월 22일", time="오후  3시부터 4시까지"),
        ])
        actual = analyzer.analyze_transcript(turns).result.events[0]
        self.assertEqual(actual.time_text, "오후  3시부터 4시까지")
        self.assertEqual(actual.start_at.isoformat(), "2026-09-22T15:00:00+09:00")
        self.assertEqual(actual.end_at.isoformat(), "2026-09-22T16:00:00+09:00")
        self.assertEqual(actual.segment_ids, [1, 2, 3])

    def test_grounded_calendar_weekdays_and_korean_hours_are_normalized(self):
        turns = transcript(
            ("A", "이천이십육년 십 이월 구일 수요일 오후 두 시에 점검합니다."),
            ("B", "제가 십이월 십일 목요일 오후 다섯 시까지 표를 공유하겠습니다."),
            call_started_at="2026-12-07T09:00:00+09:00",
        )
        deadline = "십이월 십일 목요일 오후 다섯 시까지"
        self.chat.return_value = response(
            [1, 2], events=[event([1], date="12월 9일", time="수요일 오후 두 시")],
            tasks=[{"title": "표 공유", "status": "confirmed", "deadline_text": "십이월 십일 목요일 오후 다섯시까지",
                    "assignee_segment_id": 2, "segment_ids": [2]}],
        )
        result = analyzer.analyze_transcript(turns).result
        meeting, = result.events
        task, = result.tasks
        self.assertEqual(meeting.start_at.isoformat(), "2026-12-09T14:00:00+09:00")
        self.assertIsNone(meeting.end_at)
        self.assertEqual(meeting.date_text, "이천이십육년 십 이월 구일 수요일")
        self.assertEqual(meeting.segment_ids, [1])
        self.assertEqual(task.due_at.isoformat(), "2026-12-10T17:00:00+09:00")
        self.assertEqual((task.deadline_text, task.segment_ids), (deadline, [2]))

    def test_grounded_but_ambiguous_or_inconsistent_dates_and_hours_remain_unresolved(self):
        for date, time in (
            ("수요일", "오후 두 시"),
            ("12월 9일 목요일", "오후 두 시"),
            ("12월 9일 수요일", "두 시"),
        ):
            with self.subTest(date=date, time=time):
                turns = transcript(("A", f"{date} {time}에 점검합니다."),
                                   call_started_at="2026-12-07T09:00:00+09:00")
                self.chat.return_value = response([1], events=[event([1], date=date, time=time)])
                result = analyzer.analyze_transcript(turns).result
                meeting, = result.events
                self.assertIsNone(meeting.start_at)
                self.assertEqual((meeting.date_text, meeting.time_text), (date, time))
                self.assertEqual(result.needs_review[0].segment_ids, [1])

    def test_weekday_requires_a_unique_cited_date_and_range_requires_period(self):
        dated = ("A", "십이월 구일 수요일 오후 세시부터 세 시 반까지 점검합니다.")
        meeting = event([1], date="수요일", time="오후 세시부터 세 시 반까지")
        self.chat.return_value = response([1], events=[meeting])
        result = analyzer.analyze_transcript(transcript(dated, call_started_at="2026-12-07T09:00:00+09:00"))
        actual, = result.result.events
        self.assertEqual(actual.start_at.isoformat(), "2026-12-09T15:00:00+09:00")
        self.assertEqual(actual.end_at.isoformat(), "2026-12-09T15:30:00+09:00")

        alternative = ("B", "십이월 십육일 수요일도 가능합니다.")
        self.chat.return_value = response([1, 2], events=[meeting | {"segment_ids": [1, 2]}])
        result = analyzer.analyze_transcript(
            transcript(dated, alternative, call_started_at="2026-12-07T09:00:00+09:00"),
        ).result
        self.assertIsNone(result.events[0].start_at)
        self.assertEqual(result.needs_review[0].segment_ids, [1, 2])

    def test_split_range_and_deadline_can_remain_unresolved(self):
        turns = transcript(
            ("A", "회의는 9월 22일 오후 3시부터"),
            ("A", "4시까지로 잡죠."),
            ("B", "제가 금요일에 표를 드리겠습니다."),
            ("B", "오후 2시까지요."),
        )
        meeting = event([1, 2], date="9월 22일", time="오후 3시부터 4시까지")
        task = {"title": "표 전달", "status": "confirmed", "deadline_text": "금요일 오후 2시까지",
                "assignee_segment_id": 3, "segment_ids": [3, 4]}
        self.chat.return_value = response([1, 2, 3, 4], events=[meeting], tasks=[task])
        recovered = analyzer.analyze_transcript(turns).result
        self.assertIsNone(recovered.events[0].time_text)
        self.assertIsNone(recovered.tasks[0].deadline_text)
        self.assertEqual(recovered.events[0].date_text, "9월 22일")
        self.assertTrue(any(item.segment_ids == [1, 2] and "일정 시각" in item.reason
                            for item in recovered.needs_review))
        self.assertTrue(any(item.segment_ids == [3, 4] and "할 일 기한" in item.reason
                            for item in recovered.needs_review))

        self.chat.return_value = response(
            [1, 2, 3, 4], events=[meeting | {"time_text": None}], tasks=[task | {"deadline_text": None}],
            reviews=[{"reason": "할 일 기한 확인", "segment_ids": [3, 4]}],
        )
        result = analyzer.analyze_transcript(turns).result
        self.assertIsNone(result.events[0].start_at)
        self.assertIsNone(result.events[0].end_at)
        self.assertIsNone(result.tasks[0].due_at)
        self.assertEqual([item.segment_ids for item in result.needs_review], [[3, 4], [1, 2]])

    def test_changes_and_cancellations_are_reconciled_after_all_chunks(self):
        for status, turn, final in (
            ("confirmed", "방금 회의는 24일로 변경합니다.", event([1, 2], date="24일")),
            ("cancelled", "방금 회의는 취소합니다.", event([1, 2], status="cancelled")),
        ):
            with self.subTest(status=status):
                local = event([2], date=final["date_text"] if status == "confirmed" else None,
                              time=None, status=status)
                self.chat.side_effect = [
                    response([1], events=[event([1])]),
                    response([2], events=[local]),
                    response([1, 2], events=[final]),
                ]
                run = analyzer.analyze_transcript(transcript(T01, ("B", turn)), chunk_segments=1)
                self.assertEqual(len(run.result.events), 1)
                actual = run.result.events[0]
                self.assertEqual(actual.segment_ids, [1, 2])
                self.assertEqual(actual.status, status)
                self.assertEqual(actual.start_at.day, 24 if status == "confirmed" else 22)
                self.assertEqual([call.segment_ids for call in run.requests], [(1,), (2,), (1, 2)])

    def test_mid_chunk_timeout_and_missing_merge_evidence_fail_whole_analysis(self):
        turns = transcript(T01, AGREEMENT)
        self.chat.side_effect = [response([1], events=[event([1])]), TimeoutError()]
        with self.assertRaisesRegex(analyzer.AnalysisFailure, "TIMEOUT") as context:
            analyzer.analyze_transcript(turns, chunk_segments=1)
        self.assertEqual(context.exception.stage, "chunk:2")
        self.assertEqual(context.exception.segment_ids, (2,))
        self.assertEqual(len(context.exception.requests), 1)
        self.assertEqual(self.chat.call_count, 2)
        self.chat.side_effect = [
            response([1], events=[event([1])]), response([2]), response([2]),
        ]
        with self.assertRaisesRegex(analyzer.AnalysisFailure, "INCOMPLETE_MERGE"):
            analyzer.analyze_transcript(turns, chunk_segments=1)

    def test_merge_reuses_identical_summary_evidence_and_retains_distinct_candidate_ids(self):
        filler = ("B", "결과 파일을 열었습니다.")
        turns = transcript(T01, filler, filler, ("B", "방금 회의는 취소합니다."))
        self.chat.side_effect = [
            response([1], events=[event([1])]),
            response([2], reviews=[{"reason": "파일 확인", "segment_ids": [2]}]),
            response([3], reviews=[{"reason": "파일 확인", "segment_ids": [3]}]),
            response([4], events=[event([4], date=None, time=None, status="cancelled")]),
            response([1, 4], events=[event([1, 4], status="cancelled")]),
        ]
        run = analyzer.analyze_transcript(turns, chunk_segments=1)
        self.assertEqual(run.requests[-1].segment_ids, (1, 2, 4))
        self.assertEqual(run.result.events[0].segment_ids, [1, 4])
        self.assertEqual([item.segment_ids for item in run.result.needs_review], [[2], [3]])

    def test_merge_keeps_an_explicit_review_omitted_from_the_model_merge(self):
        lines = ("제시 금액은 십만 원입니다.", "이십만 원이라고 들었습니다.", "금액을 다시 확인해야 합니다.")
        quotes = [{"text": line, "segment_ids": [index]} for index, line in enumerate(lines[:2], 1)]
        self.chat.side_effect = [
            response([1], contracts=quotes[:1]),
            response([2], contracts=quotes[1:]),
            response([3], reviews=[{"reason": "금액 확인 필요", "segment_ids": [3]}]),
            response([1, 2, 3], contracts=quotes, reviews=[{"reason": "금액 충돌", "segment_ids": [1, 2]}]),
        ]
        result = analyzer.analyze_transcript(transcript(*zip(("A", "B", "A"), lines, strict=True)),
                                             chunk_segments=1).result
        self.assertEqual([item.segment_ids for item in result.needs_review], [[1, 2], [3]])
        self.assertEqual(len(result.contract_mentions), 2)

    def test_merge_can_move_a_declined_event_to_review_and_keep_one_final_delivery(self):
        turns = transcript(
            ("A", "화요일 오전 10시에 점검 회의를 하면 어떨까요?"),
            ("B", "화요일 회의는 어렵습니다. 제가 대신 내일 오후 2시까지 사진을 찍어 보내겠습니다."),
        )
        task = {"title": "사진 촬영 및 전달", "status": "confirmed", "deadline_text": "내일 오후 2시까지",
                "assignee_segment_id": 2, "segment_ids": [2]}
        self.chat.side_effect = [
            response([1], events=[event([1], date="화요일", time="오전 10시", status="proposed")]),
            response([2], tasks=[task | {"title": "사진 촬영"}, task | {"title": "사진 전달"}]),
            response([1, 2], tasks=[task], reviews=[{"reason": "회의 시각 미합의", "segment_ids": [1, 2]}]),
        ]
        run = analyzer.analyze_transcript(turns, chunk_segments=1)
        actual, = run.result.tasks
        self.assertEqual(run.result.events, [])
        self.assertEqual(actual.due_at.isoformat(), "2026-09-20T14:00:00+09:00")
        self.assertEqual(actual.segment_ids, [2])
        self.assertEqual(run.result.needs_review[0].segment_ids, [1, 2])

    def test_deliverable_title_is_reviewed_without_removing_attended_meeting(self):
        turns = transcript(
            ("A", "제가 내일 오후 2시까지 검토 문서를 공유하겠습니다."),
            ("B", "모두 참석하는 문서 공유 회의는 내일 오후 4시로 확정합니다."),
        )
        task = {"title": "검토 문서 공유", "status": "confirmed", "deadline_text": "내일 오후 2시까지",
                "assignee_segment_id": 1, "segment_ids": [1]}
        self.chat.return_value = response([1, 2], events=[
            event([1], date="내일", time="오후 2시") | {"title": "검토 문서 공유 일정"},
            event([2], date="내일", time="오후 4시") | {"title": "검토 문서 공유 회의"},
        ], tasks=[task])
        result = analyzer.analyze_transcript(turns).result
        self.assertEqual([item.segment_ids for item in result.events], [[2]])
        self.assertEqual([item.segment_ids for item in result.tasks], [[1]])
        self.assertTrue(any(item.segment_ids == [1] and "분류 확인" in item.reason for item in result.needs_review))

    def test_merge_restores_a_grounded_deadline_for_the_identical_task_only(self):
        turns = transcript(
            ("A", "제가 내일 오후 3시까지 검토표를 공유하겠습니다."),
            ("B", "제가 오늘 오전 10시까지 통계를 보내겠습니다."),
        )
        task = {"title": "통계 전달", "status": "confirmed", "deadline_text": "오늘 오전 10시까지",
                "assignee_segment_id": 2, "segment_ids": [2]}
        wrong_deadline = "내일 오후 3시까지"
        for title, expected in (("통계 전달", "2026-09-19T10:00:00+09:00"), ("통계 작성", None)):
            with self.subTest(title=title):
                self.chat.side_effect = [
                    response([1]), response([2], tasks=[task]),
                    response([1, 2], tasks=[task | {"title": title, "deadline_text": wrong_deadline}]),
                ]
                actual, = analyzer.analyze_transcript(turns, chunk_segments=1).result.tasks
                self.assertEqual(actual.due_at.isoformat() if actual.due_at else None, expected)
                self.assertEqual(actual.segment_ids, [2])

    def test_split_handoff_with_explicit_adjacent_correction_keeps_one_task(self):
        turns = transcript(
            ("A", "제가 내일 오후 4시까지 표를 정리할게요."),
            ("A", "한 시간 당겨서 내일 오후 3시까지 표를 보내겠습니다."),
        )
        task = {"title": "표 정리", "status": "confirmed", "deadline_text": "내일 오후 3시까지",
                "assignee_segment_id": 1, "segment_ids": [1]}
        self.chat.return_value = response([1, 2], tasks=[
            task, task | {"title": "표 정리 및 전달", "assignee_segment_id": 2, "segment_ids": [2]},
        ])
        result = analyzer.analyze_transcript(turns).result
        actual, = result.tasks
        self.assertEqual((actual.title, actual.assignee_segment_id, actual.segment_ids), ("표 정리 및 전달", 1, [1, 2]))
        self.assertEqual(actual.due_at.isoformat(), "2026-09-20T15:00:00+09:00")

    def test_chunk_cannot_cite_id_outside_its_input(self):
        self.chat.return_value = response([2])
        with self.assertRaisesRegex(analyzer.AnalysisFailure, "INVALID_EVIDENCE"):
            analyzer.analyze_transcript(transcript(T01, AGREEMENT), chunk_segments=1)
        self.chat.assert_called_once()

    def test_time_grounding_keeps_missing_invalid_and_unsupported_values_for_review(self):
        for date, time, reference, start, end in (
            ("내일", "오후 3시부터 4시까지", None, None, None),
            ("내일", "오후 3시", "2026-12-30T23:30:00Z", "2027-01-01T15:00:00+09:00", None),
            ("2026년 9월 22일", "오후 4시부터 3시까지", None, "2026-09-22T16:00:00+09:00", None),
            ("2026년 9월 22일", "오후 11시부터 오전 1시까지", None, "2026-09-22T23:00:00+09:00", None),
            ("2026년 9월 22일", "오후 11시부터 다음 날 오전 1시까지", None,
             "2026-09-22T23:00:00+09:00", "2026-09-23T01:00:00+09:00"),
            ("2026년 9월 31일", "오후 3시부터 4시까지", None, None, None),
            ("2026년 9월 22일", "종일", None, None, None),
            ("2026년 9월 22일", "매주 오후 3시부터 4시까지", None, None, None),
        ):
            with self.subTest(date=date, time=time, reference=reference):
                turns = transcript(("A", f"{date} {time} 회의를 합니다."), call_started_at=reference)
                self.chat.return_value = response([1], events=[event([1], date=date, time=time)])
                result = analyzer.analyze_transcript(turns).result
                actual = result.events[0].model_dump(mode="json")
                self.assertEqual((actual["start_at"], actual["end_at"]), (start, end))
                self.assertEqual(bool(result.needs_review), start is None)

    def test_task_owner_is_taken_from_the_cited_turn(self):
        turns = transcript(
            ("A", "제가 자료를 내일 오후 2시까지 보내겠습니다."),
            ("B", "제가 회의실을 내일 오후 3시까지 확인하겠습니다."),
            (None, "제가 회의록을 정리하겠습니다."),
        )
        self.chat.return_value = response([1, 2, 3], tasks=[
            {"title": title, "status": "confirmed", "assignee_segment_id": idx,
             "segment_ids": [idx], "deadline_text": deadline}
            for idx, (title, deadline) in enumerate((
                ("자료 전달", "내일 오후 2시까지"), ("회의실 확인", "내일 오후 3시까지"), ("회의록 정리", None),
            ), 1)
        ])
        result = analyzer.analyze_transcript(turns).result
        self.assertEqual([task.assignee for task in result.tasks], ["A", "B", None])
        self.assertEqual([task.due_at.hour if task.due_at else None for task in result.tasks], [14, 15, None])
        self.assertEqual([item.segment_ids for item in result.needs_review], [[3]])

    def test_planner_keeps_overlap_only_when_the_next_utterance_fits(self):
        turns = transcript(T01, AGREEMENT, ("A", "다음 안건으로 넘어가겠습니다."))
        prompt = analyzer.load_system_prompt()
        chunks = analyzer.plan_chunks(turns.segments, prompt, chunk_segments=2)
        self.assertEqual([[s.segment_id for s in chunk] for chunk in chunks], [[1, 2], [2, 3]])
        one = analyzer.compact_json({"segments": [turns.segments[0].model_dump(mode="json")]})
        exact = analyzer.byte_size(prompt) + analyzer.byte_size(one)
        with patch.object(analyzer, "PROMPT_BUDGET", exact):
            self.chat.return_value = response([1])
            run = analyzer.analyze_transcript(transcript(T01))
            self.assertEqual(run.requests[0].prompt_bytes, exact)
        self.chat.reset_mock()
        with patch.object(analyzer, "PROMPT_BUDGET", analyzer.byte_size(prompt)):
            with self.assertRaisesRegex(analyzer.AnalysisFailure, "INPUT_TOO_LONG"):
                analyzer.analyze_transcript(transcript(T01))
        self.chat.assert_not_called()

    def test_mid_chunk_oom_and_cancellation_do_not_run_the_merge(self):
        for error, code in (
            (analyzer.ResponseError("CUDA out of memory", 500), "OOM"),
            (KeyboardInterrupt(), "CANCELLED"),
        ):
            with self.subTest(code=code):
                self.chat.reset_mock()
                self.chat.side_effect = [response([1]), error]
                with self.assertRaisesRegex(analyzer.AnalysisFailure, code):
                    analyzer.analyze_transcript(transcript(T01, AGREEMENT), chunk_segments=1)
                self.assertEqual(self.chat.call_count, 2)

    def test_more_than_eight_chunks_are_processed(self):
        turns = transcript(*(T01 for _ in range(18)))
        self.chat.side_effect = lambda **request: response(
            [json.loads(request["messages"][1]["content"])["segments"][0]["segment_id"]]
        )
        run = analyzer.analyze_transcript(turns, chunk_segments=1)
        self.assertEqual([request.segment_ids for request in run.requests if request.stage.startswith("chunk:")],
                         [(number,) for number in range(1, 19)])

    def test_eighteen_segments_with_oversized_combined_evidence_are_merged_in_batches(self):
        turns = transcript(*(
            ("A", f"{number}번 안건입니다. " + "자료 내용을 확인했습니다. " * 14)
            for number in range(1, 18)
        ), T01)
        chunks = analyzer.plan_chunks(turns.segments, analyzer.load_system_prompt())

        def reply(**request):
            message = request["messages"][1]["content"]
            if len((request["messages"][0]["content"] + message).encode()) > analyzer.PROMPT_BUDGET:
                self.fail("Ollama request exceeds its byte budget")
            ids = [segment["segment_id"] for segment in json.loads(message)["segments"]]
            summary_ids = ids if self.chat.call_count <= len(chunks) else sorted({ids[0], ids[-1]})
            return response(summary_ids, events=[event([18])] if 18 in ids else [])

        self.chat.side_effect = reply
        run = analyzer.analyze_transcript(turns)
        self.assertEqual(run.result.events[0].segment_ids, [18])
        self.assertEqual(run.result.events[0].end_at.hour, 16)
        self.assertGreater(sum(request.stage == "merge" for request in run.requests), 1)
        self.assertEqual({i for request in run.requests if request.stage.startswith("chunk:")
                          for i in request.segment_ids}, set(range(1, 19)))

    def test_dense_evidence_preserves_review_without_approvable_times(self):
        turns = transcript(
            ("A", T01[1] + " 첫 안건을 검토합니다." * 100),
            ("B", "네, 방금 회의는 취소하겠습니다. 제가 표를 드리겠습니다." + " 두 번째 안건입니다." * 105),
        )
        task = {"title": "표 전달", "status": "confirmed", "deadline_text": None,
                "assignee_segment_id": 2, "segment_ids": [2]}
        self.chat.side_effect = [
            response([1], events=[event([1])]),
            response([2], events=[event([2], date=None, time=None, status="cancelled")], tasks=[task]),
        ]
        chunk_budget = analyzer.byte_size(analyzer.load_system_prompt()) + max(
            analyzer.byte_size(analyzer.transcript_content([s])) for s in turns.segments
        )
        self.assertLess(chunk_budget, analyzer.byte_size(analyzer.load_merge_prompt())
                        + analyzer.byte_size(analyzer.transcript_content(turns.segments)))
        with patch.object(analyzer, "PROMPT_BUDGET", chunk_budget):
            result = analyzer.analyze_transcript(turns).result
        output = analysis_payload(result, model=analyzer.MODEL_NAME, prompt=analyzer.PROMPT_VERSION, elapsed=1)
        self.assertEqual(self.chat.call_count, 2)
        self.assertIn("구간별 요약", output["summary"]["text"])
        self.assertEqual([item["confirmed"] for item in output["events"]], [False])
        self.assertEqual(output["tasks"], [])
        self.assertTrue(any(row["segment_ids"] == [2] and "표 전달" in row["reason"]
                            for row in output["needs_review"]))

    def test_large_segment_is_sliced_without_changing_its_evidence_id(self):
        speech = "자료를 확인했습니다." * 160 + " 마지막 발화입니다."
        turns = transcript(("A", speech))
        self.chat.return_value = response([1])
        run = analyzer.analyze_transcript(turns)
        self.assertGreater(len(run.requests), 1)
        self.assertTrue(all(request.stage.startswith("chunk:") and request.segment_ids == (1,)
                            for request in run.requests))
        excerpts = [json.loads(call.kwargs["messages"][1]["content"])["segments"][0]["text"]
                    for call in self.chat.call_args_list]
        self.assertEqual("".join(excerpts).replace(" ", ""), speech.replace(" ", ""))

    def test_merge_response_length_keeps_completed_parts_for_review(self):
        self.chat.side_effect = [response([1], events=[event([1])]), response([2]),
                                 response([1, 2], done_reason="length")]
        run = analyzer.analyze_transcript(transcript(T01, AGREEMENT), chunk_segments=1)
        self.assertEqual(self.chat.call_count, 3)
        self.assertEqual(run.result.events[0].status, "uncertain")
        self.assertIn("구간별 요약", run.result.summary.text)

    def test_shortened_merge_that_loses_evidence_keeps_checked_parts(self):
        turns = transcript(
            ("A", T01[1] + " 첫 안건을 검토합니다." * 45),
            ("B", AGREEMENT[1] + " 두 번째 안건입니다." * 45),
        )
        for merge_reply in (response([2]), response([2], events=[event([99])])):
            with self.subTest(merge_reply=merge_reply):
                self.chat.reset_mock()
                self.chat.side_effect = [response([1], events=[event([1])]), response([2]), merge_reply]
                run = analyzer.analyze_transcript(turns)
                self.assertEqual(self.chat.call_count, 3)
                self.assertNotIn("\n\n예시\n", self.chat.call_args.kwargs["messages"][0]["content"])
                self.assertEqual([item.segment_ids for item in run.result.events], [[1]])
                self.assertEqual(run.result.events[0].status, "uncertain")

    def test_shortened_merge_keeps_a_delivery_and_routes_uncovered_proposal_to_review(self):
        turns = transcript(
            ("A", T01[1] + " 첫 안건을 검토합니다." * 37),
            ("B", "제가 내일 오후 2시까지 사진을 보내겠습니다." + " 다음 안건을 검토합니다." * 37),
        )
        task = {"title": "사진 전달", "status": "confirmed", "deadline_text": "내일 오후 2시까지",
                "assignee_segment_id": 2, "segment_ids": [2]}
        self.chat.side_effect = [
            response([1], events=[event([1], status="proposed")]),
            response([2], tasks=[task]),
            response([2], tasks=[task]),
        ]
        result = analyzer.analyze_transcript(turns, chunk_segments=1).result
        self.assertEqual(result.events, [])
        self.assertEqual([item.segment_ids for item in result.needs_review], [[1]])
        self.assertEqual(result.tasks[0].due_at.isoformat(), "2026-09-20T14:00:00+09:00")
        self.assertNotIn("\n\n예시\n", self.chat.call_args.kwargs["messages"][0]["content"])

    def test_finished_model_response_at_whole_analysis_deadline_is_discarded(self):
        self.chat.return_value = response([1])
        with patch.object(analyzer.time, "monotonic", side_effect=[0, 1799, 1800]):
            with self.assertRaisesRegex(analyzer.AnalysisFailure, "TIMEOUT"):
                analyzer.analyze_transcript(transcript(T01))
        self.assertEqual(self.client.call_args.kwargs["timeout"], 1)

    def test_t01_score_rejects_real_ids_that_do_not_include_the_agreement(self):
        cases = load_cases()
        self.chat.return_value = response([1, 2], events=[event([1])])
        result = analyzer.analyze_transcript(make_transcript(cases["T01"])).result
        self.assertEqual(score(cases["T01"], result), ["MISSING_EVENT_EVIDENCE"])

    def test_abbreviated_day_grammar_does_not_offer_a_composed_date(self):
        turns = transcript(T01, ("B", "방금 회의는 24일로 변경합니다."))
        schema = analyzer.extraction_schema(turns.segments)
        choices = schema["$defs"]["ExtractedEvent"]["properties"]["date_text"]
        self.assertEqual(choices, {"enum": ["2026년 9월 22일", "24일", None]})

    def test_cited_affirmative_day_replacement_cannot_leave_a_stale_date(self):
        for verb, day in (("변경합니다", 24), ("변경하지 않습니다", 22)):
            with self.subTest(verb=verb):
                self.chat.return_value = response([1, 2], events=[event([1, 2])])
                turns = transcript(T01, ("B", f"방금 회의는 22일 대신 24일 오후 3시부터 4시로 {verb}."))
                item = analyzer.analyze_transcript(turns).result.events[0]
                self.assertEqual(item.start_at.day, day)
                self.assertEqual(item.end_at.hour, 16)
                self.assertEqual(item.segment_ids, [1, 2])

    def test_confirmed_day_change_is_visible_in_a_summary_of_the_earlier_proposal(self):
        case = load_cases()["T06"]
        reply = response([1], events=[event([1, 2, 3], date="24일", time="오후 3시부터 4시")])
        payload = json.loads(reply.message.content)
        payload["summary"]["text"] = "2026년 9월 22일 오후 3시 회의를 제안했다."
        reply.message.content = json.dumps(payload)
        self.chat.return_value = reply
        result = analyzer.analyze_transcript(make_transcript(case)).result
        self.assertIn("24일", result.summary.text)
        self.assertEqual(result.summary.segment_ids, [1, 2, 3])
        self.assertEqual(score(case, result), [])

    def test_one_ordinal_appointment_turn_is_not_evidence_for_another_date(self):
        case = load_cases()["T10"]
        self.chat.return_value = response([2, 3], events=[
            event([2, 3], time="오후 3시부터 4시", status="proposed"),
            event([2, 3], date="24일", time="오후 3시부터 4시", status="proposed")
            | {"title": "두 번째 검토 회의"},
        ])
        result = analyzer.analyze_transcript(make_transcript(case)).result
        self.assertEqual([item.segment_ids for item in result.events], [[2], [2, 3]])
        self.assertEqual(score(case, result), [])

    def test_explicit_cancellation_can_join_original_and_later_evidence(self):
        original = event([1], status="proposed")
        cancelled = event([2], status="cancelled")
        self.chat.return_value = response([1, 2], events=[original, cancelled])
        turns = transcript(T01, ("B", "방금 정한 테스트 프로젝트 회의는 취소합니다."))
        run = analyzer.analyze_transcript(turns)
        self.assertEqual(len(run.result.events), 1)
        self.assertEqual(run.result.events[0].status, "cancelled")
        self.assertEqual(run.result.events[0].segment_ids, [1, 2])
        turns = transcript(T01, ("B", "방금 정한 다른 회의는 취소합니다."))
        with self.assertRaisesRegex(analyzer.AnalysisFailure, "UNGROUNDED_VALUE"):
            analyzer.analyze_transcript(turns)

    def test_bad_date_and_deadline_keep_reviewable_candidates_without_borrowing_evidence(self):
        turns = transcript(
            ("A", "9월 24일은 별도 견본 점검일입니다."),
            ("B", "회의실 예약은 내일 오후 2시까지 하겠습니다."),
            ("A", "견본 제작비는 삼만 원입니다."),
            ("B", "제가 표를 보내겠습니다. 기한은 나중에 알려주세요."),
            ("A", "회의 시각은 오전 9시부터 10시까지입니다. 날짜는 다시 확인하죠."),
        )
        unsupported_date = "9월 24일"
        unsupported_deadline = "내일 오후 2시까지"
        self.chat.return_value = response(
            [4, 5], events=[event([5], date=unsupported_date, time="오전 9시부터 10시까지")],
            tasks=[{"title": "표 전달", "status": "confirmed", "deadline_text": unsupported_deadline,
                    "assignee_segment_id": 4, "segment_ids": [4]}],
            contracts=[{"text": "견본 제작비는 삼만 원입니다.", "segment_ids": [3]}],
        )
        draft = json.loads(self.chat.return_value.message.content)
        draft["summary"]["text"] = f"회의 날짜는 {unsupported_date}, 표 전달 기한은 {unsupported_deadline}."
        self.chat.return_value.message.content = json.dumps(draft)

        result = analyzer.analyze_transcript(turns).result
        meeting, task = result.events[0], result.tasks[0]
        self.assertEqual((meeting.date_text, meeting.time_text, meeting.segment_ids),
                         (None, "오전 9시부터 10시까지", [5]))
        self.assertEqual((task.deadline_text, task.due_at, task.segment_ids), (None, None, [4]))
        self.assertIsNone(meeting.start_at)
        self.assertIsNone(meeting.end_at)
        self.assertNotIn(unsupported_date, result.summary.text)
        self.assertNotIn(unsupported_deadline, result.summary.text)
        self.assertEqual(result.contract_mentions[0].segment_ids, [3])
        self.assertTrue(any(item.segment_ids == [5] and "날짜" in item.reason for item in result.needs_review))
        self.assertTrue(any(item.segment_ids == [4] and "기한" in item.reason for item in result.needs_review))

        payload = analysis_payload(result, model=analyzer.MODEL_NAME, prompt=analyzer.PROMPT_VERSION, elapsed=1)
        self.assertEqual(payload["events"][0]["segment_ids"], [5])
        self.assertIsNone(payload["events"][0]["start"])
        self.assertFalse(payload["events"][0]["confirmed"])
        self.assertEqual(payload["tasks"], [{"title": "표 전달", "due_at": None, "segment_ids": [4]}])
        envelope = dict(payload, schema_version=2, synthetic=False, input_artifact_version=1, input_sha256="0" * 64,
                        job_id="00000000-0000-0000-0000-000000000001",
                        attempt_id="00000000-0000-0000-0000-000000000002",
                        input_artifact_id="00000000-0000-0000-0000-000000000003")
        self.assertEqual(validate_result(envelope, "ANALYSIS", 5), envelope)
        self.chat.assert_called_once()
