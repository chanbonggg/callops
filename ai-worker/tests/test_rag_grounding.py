from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import rag


def row(key, name, text, speaker=None):
    return rag.AnswerEvidence(id=key, call_id=key, counterparty=name, start=0, end=1,
                              text=text, speaker=speaker).prompt_row()


class GroundingTests(unittest.TestCase):
    def test_repair_response(self):
        good = {"answer": "확정", "reason": None, "segment_ids": ["x"]}
        for invalid in (dict(good, reason="모름"), dict(good, answer=None), "{",
                        dict(good, segment_ids=["other"]), dict(good, segment_ids=[])):
            client = Mock()
            client.chat.side_effect = [self.reply(invalid), self.reply(good)]
            result = rag.draft_answer(client, "질문", {"evidence": [{"id": "x"}]}, {"x": {}})
            self.assertEqual(result.answer, "확정")
            self.assertEqual(client.chat.call_count, 2)
            self.assertIn("anyOf", client.chat.call_args.kwargs["format"])

    @staticmethod
    def reply(data):
        reply = Mock(done=True, done_reason="stop")
        reply.message.tool_calls = None
        reply.message.content = data if isinstance(data, str) else json.dumps(data)
        return reply

    def test_blank_normalization_and_retry_limit(self):
        client = Mock()
        data = {"answer": " 보내기로 함 ", "reason": "  ", "segment_ids": ["x"]}
        client.chat.return_value = self.reply(data)
        result = rag.draft_answer(client, "질문", {"evidence": []}, {"x": {}})
        self.assertEqual(result.answer, "보내기로 함")
        self.assertEqual(client.chat.call_count, 1)
        client.chat.return_value = self.reply(dict(data, reason="상충"))
        with self.assertRaises(rag.ResponseFailure) as failure:
            rag.draft_answer(client, "질문", {"evidence": []}, {"x": {}})
        self.assertEqual(failure.exception.code, "INVALID_RESPONSE_SCHEMA")
        self.assertEqual(client.chat.call_count, 3)

    def ask(self, question, rows, *answers):
        drafts = iter(answers)
        self.inputs = []

        def respond(client, prompt, payload, schema, **kwargs):
            if schema is rag.AnswerReview:
                return schema(correction=None, additional_segment_ids=[])
            if "summaries" in payload:
                return schema(answer=next(drafts), reason=None, segment_ids=["x", "y"])
            self.inputs.append(payload)
            return schema(answer=next(drafts), reason=None,
                          segment_ids=[item["id"] for item in payload["evidence"]])

        with patch.object(rag, "request_response", respond):
            return rag.generate_answer(None, question, {}, rows, rag.load_prompts())

    def test_separate(self):
        rows = [row("x", "가상정밀", "도면입니다"), row("y", "가상공구", "견적서입니다")]
        result = self.ask("가상정밀과 가상공구의 서류는 각각 뭐야?", rows, "도면", "견적서")
        self.assertEqual([p["evidence"] for p in self.inputs], [[rows[0]], [rows[1]]])
        self.assertIn("가상정밀: 도면", result.answer)
        self.assertIn("가상공구: 견적서", result.answer)
        self.assertEqual(result.segment_ids, ["x", "y"])

    def test_comparison(self):
        rows = [row("x", "가상정밀", "수요일 방문"), row("y", "가상공구", "목요일 방문")]
        result = self.ask("가상정밀과 가상공구 중 어디가 먼저야?", rows, "수요일", "목요일", "가상정밀이 먼저입니다.")
        self.assertTrue(result.answer.endswith("가상정밀이 먼저입니다."))

    def test_swapped_names(self):
        rows = [row("x", "가상정밀", "도면"), row("y", "가상공구", "견적서")]
        result = self.ask("가상정밀과 가상공구 서류는?", rows, "가상공구 도면", "가상정밀 견적서")
        self.assertIsNone(result.answer)

    def test_short_affirmation(self):
        result = self.ask("팩스로 보냈나요?", [row("x", "가상정밀", "메일로 보냈어요.")], "네.")
        self.assertIsNone(result.answer)

    def test_premise(self):
        result = self.ask("팩스로 보내나요?", [row("x", "가상정밀", "메일로 보내겠습니다.")], "네, 팩스입니다.")
        self.assertIsNone(result.answer)

    def test_status(self):
        for text in ("내일 보내겠습니다.", "발송 취소했습니다.", "발송은 미정입니다.", "아직 안 보냈어요."):
            with self.subTest(text=text):
                self.assertIsNone(self.ask("이미 보냈나요?", [row("x", "가상정밀", text)], "발송 완료입니다.").answer)
        self.assertIsNotNone(self.ask("보냈나요?", [row("x", "가상정밀", "보냈습니다.")], "발송 완료입니다.").answer)

    def test_status_inventions(self):
        for claim in ("발송 취소입니다.", "발송은 미정입니다.", "발송 예정입니다.", "이미 보냈습니다."):
            with self.subTest(claim=claim):
                result = self.ask("발송 상태는?", [row("x", "가상정밀", "보냈나요?")], claim)
                self.assertIsNone(result.answer)

    def test_date_only_deadline_cannot_gain_a_clock_time(self):
        rows = [row("x", "가상정밀", "명단은 목요일 중에만 받으면 됩니다.")]
        for claim in ("2026-12-10T17:00", "오후 5시까지입니다."):
            self.assertIsNone(self.ask("자료를 몇 시까지 보내야 해?", rows, claim).answer)
        agreed = [row("y", "가상정밀", "명단은 오후 5시까지 보내 주세요.")]
        self.assertEqual(self.ask("몇 시까지 보내야 해?", agreed, "17:00").answer, "17:00")

    def test_correction(self):
        result = self.ask("팩스였나요?", [row("x", "가상정밀", "메일입니다.")], "팩스가 아닌 메일입니다.")
        self.assertEqual(result.answer, "팩스가 아닌 메일입니다.")

    def test_scope_review(self):
        draft = rag.GroundedAnswer(answer="오전 9시입니다. 장소는 본사입니다.", reason=None, segment_ids=["x"])
        review = rag.AnswerReview(additional_segment_ids=[], correction=rag.GroundedAnswer(
            answer="오전 9시입니다.", reason=None, segment_ids=["x"]))
        with patch.object(rag, "request_response", side_effect=[draft, review]) as request:
            result = rag.generate_answer(None, "몇 시인가요?", {}, [row("x", "가상정밀", "본사 오전 9시")],
                                         rag.load_prompts())
        self.assertIn("묻지 않은", request.call_args.args[1])
        self.assertEqual(result.answer, "오전 9시입니다.")

    def test_speaker(self):
        for speaker in ("A", None):
            result = self.ask("누가 보내나요?", [row("x", "가상정밀", "제가 보내겠습니다.", speaker)], "화자 B입니다.")
            self.assertIsNone(result.answer)
