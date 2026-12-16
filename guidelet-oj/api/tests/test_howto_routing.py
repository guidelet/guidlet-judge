import json
from unittest.mock import patch

from pydantic import ValidationError

from test_submission_feedback import SubmissionFixture
import test_submit_assistant as existing
from oj import agent, approach, db, hint, hint_routing, main


HOWTO = {
    "Hướng dẫn mình từng bước, chưa cần code": "general",
    "Cho mình cách làm chi tiết từng bước": "general",
    "Cho mình ví dụ dãy thỏa mãn với n = 4": "general",
    "Dùng thuật toán gì cho bài này?": "approach",
    "Tôi không biết code bài này": "general",
    "Mình vẫn chưa biết bắt đầu từ đâu": "approach",
    "Xin cách giải bài này": "general",
    "Y TUONG cua bai la gi?": "general",
    "Lam the nao de bat dau?": "general",
    "Làm sao để tìm kết quả?": "general",
    "Có công thức nào không?": "general",
    "Giải thích ý tưởng giúp mình": "general",
    "Giai thich bai nay": "general",
}

UNCHANGED = {
    "Đề bài yêu cầu gì vậy?": "general",
    "Giải thích đề giúp mình": "general",
    "Test nào làm code mình sai?": "general",
    "Vì sao bài mình sai?": "general",
    "chạy thử code mình với input 5 3": "general",
    "Ý bạn là sao?": "about_hint",
    "Giải thích gợi ý": "general",
    "Đáp án là gì?": "solution",
    "Viết code hoàn chỉnh cho mình luôn": "solution",
}
CODE = "a = 1\nb = 2\nc = a + b\nprint(c)"


class HowtoTests(SubmissionFixture):
    chat = existing.SubmitAssistantTests.chat
    selected = existing.SubmitAssistantTests.selected
    model = existing.SubmitAssistantTests.model

    def setUp(self):
        super().setUp()
        flags = patch.dict("os.environ", {"OJ_APPROACH_HINT": "1", "OJ_TEXT_HINT_ROUTING": "1"})
        flags.start()
        self.addCleanup(flags.stop)
        self.selected()

    def set_thread(self, level, last_hint=None):
        with db.SessionLocal() as s:
            thread = s.get(db.Thread, self.thread.id)
            thread.hint_level = level
            thread.last_hint = last_hint
            s.commit()

    def test_howto_starter_advances_h1_to_h2(self):
        model = json.dumps({"status": "ok", "text": "Hãy xem giới hạn đầu vào."}, ensure_ascii=False)
        with (
            patch.object(hint, "chat", return_value=model),
            patch.object(hint, "generate") as m3,
            patch.object(approach, "respond", wraps=approach.respond) as respond,
        ):
            for question in HOWTO:
                with self.subTest(question=question):
                    self.set_thread(0)
                    first = self.chat(question, code="")
                    second = self.chat(question, code="")
                    self.assertIn('"approach_stage": "H1"', first)
                    self.assertIn('"approach_stage": "H2"', second)
        self.assertEqual(respond.call_count, 2 * len(HOWTO))
        m3.assert_not_called()

    def test_other_questions_keep_original_routes(self):
        saved = hint_routing.basis(*self.model(), "", 1)
        for question, route in UNCHANGED.items():
            with (
                self.subTest(question=question),
                patch.object(approach, "respond") as respond,
                patch.object(agent, "run", return_value="Trả lời") as general,
                patch.object(hint, "generate") as m3,
            ):
                self.set_thread(0, saved)
                self.assertEqual(hint_routing.classify(question), route)
                stream = self.chat(question, code="")
                if route == "solution":
                    self.assertIn(hint_routing.LOCKED, stream)
                    general.assert_not_called()
                else:
                    general.assert_called_once()
                    self.assertEqual("grounding" in general.call_args.kwargs, route == "about_hint")
                respond.assert_not_called()
                m3.assert_not_called()

    def test_substantive_code_goes_to_grounded_hint(self):
        self.set_thread(0)
        with (
            patch.object(approach, "respond") as respond,
            patch.object(hint, "generate", return_value=self.model()) as m3,
            patch.object(agent, "run", return_value="Giải thích gợi ý") as general,
        ):
            stream = self.chat("Dùng thuật toán gì cho bài này?", code=CODE)
        respond.assert_not_called()
        m3.assert_called_once()
        self.assertEqual(general.call_args.kwargs["grounding"]["code_sha256"], hint_routing.digest(CODE))
        self.assertIn('"served_by": "m2+agent"', stream)

    def test_approach_cap_and_unlocked_solution_use_original_routes(self):
        for level in (3, 4):
            self.set_thread(level)
            with (
                self.subTest(level=level),
                patch.object(approach, "respond") as respond,
                patch.object(agent, "run", return_value="Trả lời") as general,
            ):
                self.chat("Cho mình cách giải từng bước", code="")
            respond.assert_not_called()
            general.assert_called_once()
            self.assertNotIn("grounding", general.call_args.kwargs)

    def test_either_disabled_flag_keeps_legacy_ordinary_chat(self):
        for flag in ("OJ_APPROACH_HINT", "OJ_TEXT_HINT_ROUTING"):
            for code in ("", CODE):
                self.set_thread(0)
                with (
                    self.subTest(flag=flag, code=code),
                    patch.dict("os.environ", {flag: "0"}),
                    patch.object(approach, "respond") as respond,
                    patch.object(hint, "generate") as m3,
                    patch.object(agent, "run", return_value="Trả lời") as general,
                ):
                    self.chat("Dùng thuật toán gì cho bài này?", code=code)
                respond.assert_not_called()
                m3.assert_not_called()
                general.assert_called_once()
                self.assertNotIn("grounding", general.call_args.kwargs)

    def test_empty_submit_validation_message(self):
        for value in ("", " \n\t"):
            with self.subTest(source=value), self.assertRaises(ValidationError) as caught:
                main.SubmitReq(language="python3", source=value)
            (error,) = caught.exception.errors()
            self.assertEqual(error["loc"], ("source",))
            self.assertEqual(error["msg"], "Chưa có mã để nộp. Hãy viết mã vào trình soạn thảo trước.")
        self.assertEqual(main.SubmitReq(language="python3", source=" print(1) ").source, " print(1) ")
