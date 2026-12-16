import json
from unittest.mock import Mock, patch

from test_submission_feedback import MODEL_ID, SubmissionFixture
from oj import admin, agent, db, feedback, hint, hint_routing, main, quality

actual_submission_wording = agent.submission_wording


def quality_fixture():
    return {"rubric": "v1.5", "B1": quality.item(3), "B2": quality.item(3), "B3": quality.item(4)}


class SubmitAssistantTests(SubmissionFixture):
    def setUp(self):
        super().setUp()
        self.env = patch.dict(
            "os.environ", {"OJ_AUTO_FEEDBACK": "1", "OJ_QUALITY": "1", "OJ_TEXT_HINT_ROUTING": "1"}
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def selected(self):
        db.set_setting("hint_model", MODEL_ID)

    def model(self, reason=None):
        return (
            "Kiểm tra biến đếm." if reason is None else None,
            {
                "served_by": f"m2:{MODEL_ID}" if reason is None else "fallback:agent",
                "fallback_reason": reason,
                "latency_s": 0.1,
                "diagnosis": {"status": "ok"},
            },
        )

    def chat(self, message, code="print(1)", **kwargs):
        with (
            patch.object(main.limits, "hit") as hit,
            patch.object(main, "StreamingResponse", side_effect=lambda body, **kw: body),
        ):
            stream = "".join(
                main.chat(self.problem.slug, main.ChatReq(message=message, code=code, **kwargs), self.user)
            )
        hit.assert_called_once_with("chat", self.user.id)
        self.assertNotIn("event: error", stream)
        return stream

    def thread_state(self):
        with db.SessionLocal() as s:
            thread = s.get(db.Thread, self.thread.id)
            return thread.hint_level, thread.last_hint, main._thread_messages(s, thread)

    def test_01_json_objects_and_parse_error_consent(self):
        cases = [
            ('{"status":"ok"}', "ok"),
            ('{"status":"ok","nested":{"x":1}}', "ok"),
            ('{"status":"ok","nested":{"x":{"y":1}}}', "ok"),
            ('{"status":"ok","text":"một dấu }"}', "ok"),
            ('```json\n{"status":"ok"}\n```', "ok"),
            ('văn bản {"status":"ok"} văn bản', "ok"),
            ('{"status":"first"} {"status":"last"} {"other":42}', "last"),
            ("văn bản {không phải JSON}", None),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                result = hint.last_json(text)
                self.assertEqual(result and result["status"], expected)
        self.selected()
        for consent in (False, True):
            self.user.consent_training = consent
            with (
                patch.object(hint, "controller_status", return_value={MODEL_ID: {"ready": True}}),
                patch.object(hint, "evidence", return_value=(None, "null")),
                patch.object(hint, "chat", side_effect=['{"status":"ok"}', "x" * 250]),
            ):
                answer, meta = hint.generate(self.user, self.problem, "", "python3", 1, Mock())
            self.assertIsNone(answer)
            self.assertEqual(meta["fallback_reason"], "parse_error")
            self.assertEqual(meta["raw_length"], 250)
            self.assertEqual(meta.get("raw_preview"), "x" * 200 if consent else None)

    def test_02_wa_posts_one_report_with_four_sections(self):
        self.selected()
        sid = self.judged("WA")
        quality.evaluate.return_value = quality_fixture()
        with patch.object(hint, "generate", return_value=self.model()) as generate:
            self.run_job()
        level, saved, messages = self.thread_state()
        self.assertEqual(level, 2)
        self.assertEqual(saved["submission_id"], sid)
        self.assertEqual(generate.call_args.kwargs["submission"].id, sid)
        self.assertEqual(sum(m.get("submission_report") == sid for m in messages), 1)
        report = messages[-1]["report"]
        self.assertEqual((report["verdict"], report["first_failed_test"]), ("WA", 1))
        self.assertEqual(report["quality"]["rubric"], "v1.5")
        self.assertEqual(report["hint"], self.get(sid)["feedback"]["hint"])
        self.assertEqual(report["learner"]["n_obs"], 1)
        self.assertTrue(self.trajectories()[-1]["exclude_from_ope"])
        self.assertEqual(self.trajectories()[-1]["request_origin"], "system_auto_after_submit")

    def test_03_ac_posts_without_hint(self):
        quality.evaluate.return_value = quality_fixture()
        sid = self.judged("AC")
        with patch.object(hint, "generate") as generate:
            self.run_job()
        generate.assert_not_called()
        report = self.thread_state()[2][-1]["report"]
        self.assertEqual(report["verdict"], "AC")
        self.assertIsNotNone(report["learner"])
        self.assertFalse(report["has_hint"])
        self.assertIsNone(report["hint"])
        self.assertEqual(self.get(sid)["quality"], quality_fixture())
        row = self.trajectories()[-1]
        self.assertEqual(row["task"]["kind"], "submission_report")
        self.assertEqual(row["task"]["hint_level"], 0)

    def test_04_low_observations_do_not_expose_a_level_label(self):
        self.selected()
        self.judged("WA")
        with patch.object(hint, "generate", return_value=self.model()):
            self.run_job()
        report = self.thread_state()[2][-1]["report"]
        self.assertEqual(report["learner"]["n_obs"], 1)
        self.assertEqual(report["learner"]["min_obs"], 5)
        self.assertFalse(report["learner"]["confident"])
        self.assertEqual(report["learner"]["level"], "—")
        self.assertEqual(report["knowledge"], {"level": None, "n_defined": 0})

    def test_05_missing_basis_never_fabricates_hint(self):
        quality.evaluate.return_value = quality_fixture()
        for reason in (None, "m2_not_ready", "parse_error", "insufficient_evidence_shown"):
            sid = self.judged("WA")
            result = (None, {"served_by": "fallback:agent", "fallback_reason": reason, "latency_s": 0})
            with patch.object(hint, "generate", return_value=result), patch.object(agent, "run") as general:
                self.run_job()
            general.assert_not_called()
            report = self.thread_state()[2][-1]["report"]
            self.assertEqual(report["verdict"], "WA")
            self.assertIsNotNone(report["learner"])
            self.assertIsNotNone(report["quality"])
            self.assertIsNone(report["hint"])
            self.assertEqual(report["hint_unavailable"], hint_routing.NO_BASIS)
            self.assertEqual(self.get(sid)["feedback"]["fallback_reason"], reason)

    def test_06_followup_reuses_matching_hint_and_refreshes_after_code_change(self):
        self.selected()
        with db.SessionLocal() as s:
            s.get(db.Thread, self.thread.id).last_hint = hint_routing.basis(*self.model(), "print(1)", 1)
            s.commit()
        with (
            patch.object(hint, "generate", return_value=self.model()) as generate,
            patch.object(agent, "run", return_value="Xem lại số đếm bước đầu.") as general,
        ):
            stream = self.chat("Ý bạn là sao?")
            generate.assert_not_called()
            self.assertEqual(
                general.call_args.kwargs["grounding"]["code_sha256"], hint_routing.digest("print(1)")
            )
            self.assertIn('"served_by": "m2+agent"', stream)
            self.chat("Dòng 11 trong gợi ý nghĩa là gì?", code="print(2)")
            self.assertEqual(generate.call_args.args[4], 1)
        self.assertEqual(self.thread_state()[1]["code_sha256"], hint_routing.digest("print(2)"))

    def test_07_meta_uses_general_agent_only(self):
        self.selected()
        with (
            patch.object(hint, "generate") as generate,
            patch.object(agent, "run", return_value="Mình sẽ giải thích kỹ hơn.") as general,
        ):
            stream = self.chat("Sao bạn trả lời ngắn vậy?")
        general.assert_called_once()
        self.assertNotIn("grounding", general.call_args.kwargs)
        generate.assert_not_called()
        self.assertIn('"served_by": "agent"', stream)

    def test_08_explicit_text_hint_moves_at_most_to_three(self):
        self.selected()
        with (
            patch.object(hint, "generate", return_value=self.model()) as generate,
            patch.object(agent, "run", return_value="Giải thích gợi ý."),
        ):
            self.chat("gợi ý tiếp")
            self.chat("gợi ý tiếp")
        self.assertEqual([call.args[4] for call in generate.call_args_list], [3, 3])
        self.assertEqual(self.thread_state()[0], 3)

    def test_09_typed_solution_stays_locked(self):
        self.selected()
        with patch.object(hint, "generate") as generate, patch.object(agent, "run") as general:
            stream = self.chat("cho mình xem lời giải")
        generate.assert_not_called()
        general.assert_not_called()
        self.assertIn(hint_routing.LOCKED, stream)
        self.assertNotIn("```", stream)

    def test_10_grounded_guard_blocks_eight_lines_at_l1_and_l2(self):
        code = "```python\n" + "print(1)\n" * 8 + "```"
        model = {"choices": [{"message": {"content": code}}]}
        with patch.object(agent, "_chat", return_value=model) as completion, db.SessionLocal() as s:
            thread = s.get(db.Thread, self.thread.id)
            for level in (1, 2):
                output = agent.run(
                    self.user,
                    self.problem,
                    thread,
                    "Giải thích",
                    "print(1)",
                    "python3",
                    "hoc",
                    level,
                    Mock(),
                    grounding={"text": "Biến đếm", "level": level},
                )
                self.assertIn(agent.SHORT_CODE_NOTICE, output)
                self.assertNotIn("print(1)", output)
                self.assertNotIn("tools", completion.call_args.kwargs)
                system = completion.call_args.args[0][0]["content"]
                self.assertIn("Biến đếm", system)
                self.assertIn(self.problem.title_vi, system)
        self.assertIn("```", agent.guard_grounded("```py\na\nb\nc\n```", 1))
        self.selected()
        with (
            patch.object(hint, "generate", return_value=self.model("parse_error")),
            patch.object(hint, "chat", return_value='{"status":"ok","next":"specific"}') as reply,
        ):
            stream = self.chat("Gợi ý")
        reply.assert_called_once()
        self.assertIn(hint_routing.NO_BASIS, stream)

    def test_11_routes_fifteen_hint_and_fifteen_other_sentences(self):
        hints = [
            "gợi ý",
            "gợi ý đi",
            "cho em gợi ý với",
            "mình bí rồi",
            "hint please",
            "bế tắc quá",
            "gợi ý tiếp",
            "nhờ gợi ý",
            "gợi ý thêm",
            "cho mình một manh mối",
            "mình mắc kẹt",
            "không biết bắt đầu từ đâu",
            "give me a hint",
            "hint 2",
            "gợi ý nhé, đừng lộ lời giải",
        ]
        other = {
            "Đề bài yêu cầu gì vậy?": "general",
            "Độ phức tạp của bài này là gì?": "general",
            "Mình nên dùng cấu trúc dữ liệu nào?": "general",
            "Chạy thử code mình với input 5 3": "general",
            "Test nào làm code mình sai?": "general",
            "Vì sao TLE?": "general",
            "Giải thích thuật toán DFS giúp mình": "general",
            "Vì sao bài mình sai?": "general",
            "Dòng 11 nghĩa là gì?": "general",
            "Sao bạn trả lời ngắn vậy?": "meta",
            "Bạn là ai?": "meta",
            "Xin chào": "meta",
            "Ý bạn là sao?": "about_hint",
            "Giải thích gợi ý vừa rồi": "about_hint",
            "Dòng 11 trong gợi ý nghĩa là gì?": "about_hint",
        }
        self.assertEqual((len(hints), len(other)), (15, 15))
        self.selected()
        with db.SessionLocal() as s:
            s.get(db.Thread, self.thread.id).last_hint = hint_routing.basis(*self.model(), "print(1)", 1)
            s.commit()
        for sentence in hints:
            with self.subTest(sentence=sentence):
                self.assertEqual(hint_routing.classify(sentence), "hint")
        for sentence, expected in other.items():
            with self.subTest(sentence=sentence):
                self.assertEqual(hint_routing.classify(sentence), expected)
                with (
                    patch.object(hint, "generate") as generate,
                    patch.object(agent, "run", return_value="Trả lời") as general,
                ):
                    self.chat(sentence)
                generate.assert_not_called()
                general.assert_called_once()
                self.assertEqual("grounding" in general.call_args.kwargs, expected == "about_hint")

    def test_disabled_text_routing_uses_original_agent_for_every_route(self):
        self.selected()
        with (
            patch.dict("os.environ", {"OJ_TEXT_HINT_ROUTING": "0"}),
            patch.object(hint, "generate") as generate,
            patch.object(agent, "run", return_value="Trả lời") as general,
        ):
            for sentence in (
                "Gợi ý tiếp",
                "Cho mình xem lời giải",
                "Giải thích gợi ý vừa rồi",
                "Chạy thử code với input 5 3",
                "Bạn là ai?",
            ):
                self.chat(sentence)
        self.assertEqual(general.call_count, 5)
        self.assertTrue(all("grounding" not in call.kwargs for call in general.call_args_list))
        generate.assert_not_called()

    def test_12_b3_examples_python_cpp_c_and_java(self):
        fixtures = {
            "python3": [
                ("for i in range(10):\nprint(i)\nif True:\nprint(1)", 1, [2, 4]),
                ("# print(1)\n# lời diễn giải\n# print(2)\nprint(3)\n# print(4)", 1, [1, 5]),
                ("# def old():\n#     return 1\nprint(2)", 2, [1, 2]),
                ("badName = 1\notherName = 2\nprint(badName + otherName)", 2, [1, 2]),
                ("print(1000000007)\nprint(1e9+7)", 3, [1, 2]),
                ("a= 1\nb= 2\nc= 10\nprint(a+b+c)", 3, [1, 2, 3]),
                (
                    "import sys\ninput = sys.stdin.readline\nN = int(input())\nfor _ in range(N):\n  print(-1, 0, 1, 2, 10, 26, 128, 256)\nprint(26, 128, 256)",
                    4,
                    [],
                ),
                ("def show():\n    return 0\n    print(1)\nshow()", 2, [3]),
                (
                    "# giữ thứ tự nhập\n# giữ thứ tự nhập\n# giữ thứ tự nhập\n# giữ thứ tự nhập\nprint(0)",
                    3,
                    [2, 3, 4],
                ),
            ],
            "cpp20": [
                ("int main() {\nif (true) {\nreturn 0;\n}\n}", 1, [2, 3]),
                (
                    "// printf();\n\n// note\n// printf();\nint main() {\n  // printf();\n  return 0;\n}",
                    1,
                    [1, 6],
                ),
                ("int main() {\n  if (true)\n    foo();\n    bar();\n  return 0;\n}", 2, [4]),
                ("int main() {\n  return 1000000007 + f(1e9+7);\n}", 3, [2]),
                (
                    "using ll = long long;\nint main() {\n  for (int i = 0; i < 2; i++) {\n    f(2);\n  }\n  return 0;\n}",
                    4,
                    [],
                ),
                (
                    "int main() {\n  int some_value = f();\n  int other_value = f();\n  int third_value = f();\n  int wrongName = f();\n  int OtherWrong = f();\n  return some_value + other_value + third_value + wrongName + OtherWrong;\n}",
                    2,
                    [5, 6],
                ),
            ],
            "java": [
                (
                    "class Main {\n  public static void main(String[] args) {\n  System.out.println(1);\n  }\n}",
                    1,
                    [3],
                ),
                (
                    "class Main {\n  public static void main(String[] args) {\n    int bad_name = 1;\n    int other_name = 2;\n    System.out.println(bad_name + other_name);\n  }\n}",
                    2,
                    [3, 4],
                ),
                (
                    "class Main {\n  public static void main(String[] args) {\n    System.out.println(1000000007);\n    System.out.println(1e9+7);\n  }\n}",
                    3,
                    [3, 4],
                ),
                (
                    "class Main {\n  static class FastReader {\n    int un_used = 42;\n  }\n  public static void main(String[] args) {\n    System.out.println(2);\n  }\n}",
                    4,
                    [],
                ),
            ],
            "c": [
                ("int main() {\n  int unused = 0;\n  return 0;\n}", 2, [2]),
                (
                    "int main() {\n  int result= 0;\n  result= 1;\n  result= 2;\n  return result;\n}",
                    3,
                    [2, 3, 4],
                ),
            ],
        }
        fixtures["cpp17"] = fixtures["cpp20"]
        for language, cases in fixtures.items():
            for source, level, lines in cases:
                with self.subTest(language=language, source=source):
                    result = quality.classify_presentation(source, language, "Đọc N số.")
                    self.assertEqual(result["level"], level)
                    self.assertEqual([entry["line"] for entry in result["evidence"]], lines)
                    if "FastReader" in source:
                        self.assertEqual(result["template_lines"], [2, 3, 4])
                    if "sys.stdin.readline" in source:
                        self.assertEqual(result["template_lines"], [2])

    def test_13_rejects_unverified_model_grades(self):
        self.assertIsNone(
            quality.validate({"B1": {"level": 1, "condition": "repeat_mergeable", "evidence": []}}, "B1", 20)[
                "level"
            ]
        )
        self.assertIsNone(
            quality.validate({"B2": {"level": 2, "condition": "misleading_names", "evidence": []}}, "B2", 20)[
                "level"
            ]
        )
        evidence = [{"line": 2, "end": 4, "note": "Bản 1"}]
        self.assertIsNone(
            quality.validate(
                {"B1": {"level": 1, "condition": "repeat_mergeable", "evidence": evidence}}, "B1", 20
            )["level"]
        )
        self.assertIsNone(
            quality.validate(
                {
                    "B2": {
                        "level": 2,
                        "condition": "misleading_names",
                        "evidence": [{"line": 21, "note": "Tên không phù hợp"}],
                    }
                },
                "B2",
                20,
            )["level"]
        )
        self.assertIsNone(
            quality.validate(
                {"B2": {"level": 2, "condition": "unknown_expression", "evidence": evidence}}, "B2", 20
            )["level"]
        )

        with patch.object(
            hint,
            "chat",
            return_value='{"status":"ok","tests":"Qua 0/1 test",'
            '"learner":"L4","next":"hãy thay toàn bộ chương trình"}',
        ):
            wording = actual_submission_wording(
                {"verdict": "WA", "passed": 0, "total": 1, "learner": None}, False, None
            )
        self.assertEqual(wording, {"tests": "Qua 0/1 test"})

    def test_14_quality_and_summary_failures_preserve_verdict(self):
        sid = self.judged("WA")
        quality.evaluate.side_effect = RuntimeError("fixture")
        agent.submission_wording.side_effect = RuntimeError("fixture")
        with patch.object(hint, "generate", side_effect=OSError("fixture")), self.assertLogs(level="ERROR"):
            self.run_job()
        result = self.get(sid)
        self.assertEqual((result["status"], result["verdict"], result["passed"]), ("done", "WA", 0))
        self.assertEqual(self.thread_state()[2][-1]["report"]["hint_unavailable"], hint_routing.NO_BASIS)

    def test_15_feature_switches(self):
        self.selected()
        with patch.dict("os.environ", {"OJ_AUTO_FEEDBACK": "0"}):
            sid = self.judged("WA")
            self.assertTrue(feedback._jobs.empty())
            self.assertEqual(self.get(sid)["feedback"]["status"], "none")
        with (
            patch.dict("os.environ", {"OJ_QUALITY": "0"}),
            patch.object(hint, "generate", return_value=self.model()),
        ):
            sid = self.judged("WA")
            self.run_job()
            quality.evaluate.assert_not_called()
            self.assertIsNone(self.get(sid)["quality"])
        with (
            patch.dict("os.environ", {"OJ_TEXT_HINT_ROUTING": "0"}),
            patch.object(hint, "generate") as generate,
            patch.object(agent, "run", return_value="Trợ lý chung") as legacy,
        ):
            self.chat("Gợi ý tiếp")
        generate.assert_not_called()
        legacy.assert_called_once()
        admin.set_assistant_feature(admin.AssistantFeatureToggle(name="quality", enabled=False), self.user)
        self.assertFalse(quality.enabled())
        admin.set_assistant_feature(
            admin.AssistantFeatureToggle(name="text_hint_routing", enabled=False), self.user
        )
        self.assertFalse(hint_routing.enabled())
