import json
from unittest.mock import patch

import test_submit_assistant as existing
from test_submission_feedback import SubmissionFixture

from oj import agent, approach, db, hint, hint_routing, policy_log, scales

extract = scales.extract


class ApproachScaleTests(SubmissionFixture):
    chat = existing.SubmitAssistantTests.chat
    model = existing.SubmitAssistantTests.model
    selected = existing.SubmitAssistantTests.selected
    thread_state = existing.SubmitAssistantTests.thread_state

    def setUp(self):
        super().setUp()
        switch = patch.dict("os.environ", {"OJ_APPROACH_HINT": "1"})
        switch.start()
        self.addCleanup(switch.stop)
        self.selected()
        self.patch(policy_log, "student_requested", lambda *_: None)

    def reference(self, code="int main() { return 0; }", language="cpp17"):
        with db.SessionLocal() as s:
            problem = s.get(db.Problem, self.problem.id)
            problem.ref_source = code
            problem.ref_language = language
            s.commit()
            return problem

    def completion(self, concept=None, rows=(1,), **extra):
        return json.dumps(
            {
                "status": "ok",
                "evidence_lines": {concept: list(rows)} if concept else {},
                "concepts": [concept] if concept else [],
                **extra,
            },
            ensure_ascii=False,
        )

    def test_16_empty_code_uses_three_approach_stages(self):
        self.reference()
        with (
            patch.object(hint, "generate") as generate,
            patch.object(
                hint, "chat", return_value=self.completion(text="Bạn có thể bắt đầu từ thứ tự dữ liệu vào.")
            ),
        ):
            for stage in range(1, 4):
                stream = self.chat(f"Gợi ý {stage}", code="", hint_request=True, hint_level=stage)
                self.assertIn(f'"approach_stage": "H{stage}"', stream)
        generate.assert_not_called()
        self.assertEqual([r["meta"]["approach_stage"] for r in self.trajectories()], ["H1", "H2", "H3"])
        self.assertTrue(all(r["exclude_from_ope"] for r in self.trajectories()))

    def test_17_starter_code_threshold(self):
        self.reference()
        cases = [
            ("#include <iostream>\nint main() {\n// TODO\nreturn 0;\n}", True),
            ("a = 1\nprint(a)", True),
            ("a = 1\nb = 2\nprint(a + b)", False),
        ]
        with (
            patch.object(hint, "generate", return_value=self.model()) as generate,
            patch.object(hint, "chat", return_value=self.completion(text="Hướng giải.")),
        ):
            for code, is_starter in cases:
                language = "cpp17" if code.startswith("#include") else "python3"
                self.assertEqual(approach.starter_code(code, language), is_starter)
                stream = self.chat("Gợi ý 1", code=code, language=language, hint_request=True, hint_level=1)
                self.assertEqual("approach_stage" in stream, is_starter)
        generate.assert_called_once()

    def test_18_explicit_approach_routes_with_starter_code(self):
        with (
            patch.object(hint, "generate") as generate,
            patch.object(hint, "chat", return_value=self.completion()),
        ):
            for question in ("Mình không biết bắt đầu từ đâu", "Dùng thuật toán gì?"):
                self.assertIn("approach_stage", self.chat(question, code="a=1\nprint(a)"))
        generate.assert_not_called()

    def test_19_locked_sample_code_and_answer(self):
        self.reference("protected_reference()")
        with patch.object(hint, "chat") as model, patch.object(hint, "generate") as generate:
            for question in ("Cho mình xem code mẫu", "Đáp án là gì?"):
                stream = self.chat(question, code="")
                self.assertIn(hint_routing.LOCKED, stream)
                self.assertNotIn("protected_reference", stream)
        model.assert_not_called()
        generate.assert_not_called()

    def test_20_six_reference_lines_and_long_code_match_are_blocked(self):
        ref = "\n".join(f"return value_{i};" for i in range(6))
        self.reference(ref)
        with patch.object(hint, "chat", return_value=self.completion(text=ref)):
            stream = self.chat("Gợi ý 2", code="", hint_request=True, hint_level=2)
        self.assertIn(agent.SHORT_CODE_NOTICE, stream)
        self.assertNotIn("return value_0", json.dumps(self.trajectories()))
        long_line = "args = [" + ",".join(f"item_{i}" for i in range(20)) + "]"
        self.assertEqual(
            approach.protected("Đây là phần tham khảo: " + long_line, "// ref\n" + long_line + "\nreturn 0;"),
            agent.SHORT_CODE_NOTICE,
        )

    def foundation(self, learner_level, foundation_level):
        self.reference()
        scales.extract.return_value = ({"duyệt đồ thị": [1]}, 4)
        with (
            patch.object(scales, "knowledge", return_value={"level": learner_level, "n_defined": 3}),
            patch.object(hint, "chat", return_value=self.completion(concept="duyệt đồ thị")) as model,
        ):
            stream = self.chat("Gợi ý 1", code="", hint_request=True, hint_level=1)
        data = json.loads(model.call_args.args[2][1]["content"])
        self.assertEqual(tuple(data["allowed_foundations"]), scales.VOCAB[foundation_level])
        self.assertNotIn("reference", data)
        self.assertNotIn("duyệt đồ thị", stream)

    def test_21_l1_learner_is_offered_l2_foundation(self):
        self.foundation("L1", 2)

    def test_22_no_reference_caps_stage_and_records_reason(self):
        with patch.object(hint, "chat", return_value=self.completion(text="Xem dữ liệu vào.")):
            stream = self.chat("Gợi ý 3", code="", hint_request=True, hint_level=3)
        self.assertIn('"approach_stage": "H2"', stream)
        self.assertIn('"fallback_reason": "no_reference"', stream)

    def test_23_profiles_normalize_concepts_and_cache(self):
        cases = [
            ("unordered_map<int, int> counts;", "cpp17", "bảng băm/từ điển", "L3"),
            ("counts = dict()", "python3", "bảng băm/từ điển", "L3"),
            ("for i, a in enumerate(values): print(i)", "python3", "vòng lặp đơn", "L1"),
        ]
        for source, language, concept, level in cases:
            problem = self.reference(source, language)
            with (
                patch.object(scales, "extract", wraps=extract),
                patch.object(hint, "chat", return_value=self.completion(concept)) as model,
            ):
                result = scales.profile(problem)
                self.assertEqual(result["prerequisite_level"], level)
                self.assertEqual(scales.profile(problem), result)
            model.assert_called_once()

    def test_24_profile_discards_invalid_lines(self):
        problem = self.reference("print(1)", "python3")
        with (
            patch.object(scales, "extract", wraps=extract),
            patch.object(hint, "chat", return_value=self.completion("cây", (0, 2))),
        ):
            result = scales.profile(problem)
        self.assertIsNone(result["prerequisite_level"])
        self.assertEqual(result["concepts"], [])

    def test_25_diagnosis_closed_vocabulary_and_template_exclusion(self):
        for concept, rows, expected in [
            ("đệ quy", (2,), "L4"),
            ("vòng lặp đơn", (2,), "L1"),
            (None, (), scales.UNKNOWN),
            ("cây", (1,), scales.UNKNOWN),
        ]:
            sid = self.add_submission(status="done", verdict="AC")
            with db.SessionLocal() as s:
                sub = s.get(db.Submission, sid)
                sub.source = "input = sys.stdin.readline\nprint(1)"
            with (
                patch.object(scales, "extract", wraps=extract),
                patch.object(hint, "chat", return_value=self.completion(concept, rows)),
            ):
                result = scales.diagnose(sub, None)
            self.assertEqual(result["estimated_level"], expected)

    def test_26_verdict_does_not_adjust_s2(self):
        scales.extract.return_value = ({"đệ quy": [1]}, 4)
        for verdict, passed, group, band in [
            ("WA", 3, "lỗi thật", "< 50%"),
            ("TLE", 10, "chưa tối ưu", None),
        ]:
            sid = self.add_submission(status="done", verdict=verdict, passed=passed, total=10)
            with db.SessionLocal() as s:
                result = scales.diagnose(s.get(db.Submission, sid), None)
            self.assertEqual(result["estimated_level"], "L4")
            self.assertEqual(result["signals"]["S4"], {"group": group, "pass_band": band})

    def test_27_median_requires_three_defined_diagnoses(self):
        for i, level in enumerate(("L3", "L1", "L2"), 1):
            self.add_submission(status="done", verdict="AC", diagnosis={"estimated_level": level})
            self.assertEqual(
                scales.knowledge(self.user.id), {"level": "L2" if i == 3 else None, "n_defined": i}
            )

    def test_28_api_exposes_distinct_pfa_and_diagnosis_without_policy_change(self):
        sid = self.judged("WA")
        before = policy_log.LOG.read_bytes()
        scales.extract.return_value = ({"đệ quy": [1]}, 4)
        with patch.object(hint, "generate", return_value=self.model()):
            self.run_job()
        value = self.get(sid)
        self.assertFalse(value["learner"]["confident"])
        self.assertEqual(value["diagnosis"]["estimated_level"], "L4")
        report = self.thread_state()[2][-1]["report"]
        self.assertEqual(report["knowledge"], {"level": None, "n_defined": 1})
        self.assertEqual(report["diagnosis"], value["diagnosis"])
        self.assertNotIn("evidence_lines", value["diagnosis"])
        self.assertEqual(policy_log.LOG.read_bytes(), before)

    def test_29_l2_learner_is_offered_l3_foundation_for_l4_problem(self):
        self.foundation("L2", 3)
