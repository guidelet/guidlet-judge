import json
import queue
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from oj import main
from oj import admin, agent, db, feedback, hint, judge, learner, policy_log, quality, scales

MODEL_ID = "m2-hint-sealion-27b"


class SubmissionFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        engine = create_engine(f"sqlite:///{self.path / 'test.sqlite3'}")
        self.addCleanup(engine.dispose)
        self.patch(db, "engine", engine)
        self.patch(db, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
        self.patch(agent, "TRAJ", self.path)
        self.patch(admin, "DATA", self.path / "admin_data")
        self.patch(learner, "DECISIONS", self.path / "learner_decisions.jsonl")
        self.patch(policy_log, "LOG", self.path / "rl1_policy_decisions.jsonl")
        self.patch(feedback, "_jobs", queue.Queue(maxsize=20))
        self.patch(hint, "_status_cache", (float("-inf"), {}))
        self.patch(scales, "extract", Mock(return_value=({}, None)))
        self.patch(quality, "evaluate", Mock(return_value=None))
        self.patch(agent, "submission_wording", Mock(return_value=None))
        self.addCleanup(patch.stopall)
        self.patch_env = patch.dict("os.environ", {"OJ_AUTO_FEEDBACK": "1", "OJ_APPROACH_HINT": "0"})
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        db.init_db()
        with db.SessionLocal() as s:
            self.user = db.User(username="student", password_hash="fixture")
            self.problem = db.Problem(
                slug="test",
                title_vi="Bài mẫu",
                n_tests=1,
                samples=[{"input": "public input", "output": "public output"}],
            )
            s.add_all([self.user, self.problem])
            s.flush()
            s.add(
                db.Testcase(
                    problem_id=self.problem.id,
                    ordinal=1,
                    input_text="SECRET_HIDDEN_INPUT",
                    expected_output="SECRET_HIDDEN_OUTPUT",
                )
            )
            self.thread = db.Thread(
                user_id=self.user.id,
                problem_id=self.problem.id,
                hint_level=2,
                messages=[{"role": "user", "content": "Gợi ý 2"}],
            )
            s.add(self.thread)
            s.commit()

    def patch(self, obj, name, value):
        return patch.object(obj, name, value).start()

    def add_submission(self, **kwargs):
        with db.SessionLocal() as s:
            sub = db.Submission(
                user_id=self.user.id,
                problem_id=self.problem.id,
                source="print(1)",
                language="python3",
                **kwargs,
            )
            s.add(sub)
            s.commit()
            return sub.id

    def judged(self, verdict):
        sid = self.add_submission()
        with patch.object(
            judge, "run_operation", return_value={"results": [{"id": "1", "verdict": verdict}]}
        ):
            judge.judge_submission(sid)
        return sid

    def get(self, sid):
        return main.submission(sid, self.user)

    def run_job(self):
        feedback.process(*feedback._jobs.get_nowait())

    def trajectories(self):
        return [
            json.loads(line)
            for p in self.path.glob("????-??-??.jsonl")
            for line in p.read_text(encoding="utf-8").splitlines()
        ]


class SubmissionTests(SubmissionFixture):
    def test_late_feedback_is_listed_at_submission_time_before_later_chat(self):
        sid = self.judged("AC")
        with db.SessionLocal() as s:
            submitted_at = s.get(db.Submission, sid).created_at
            thread = s.get(db.Thread, self.thread.id)
            thread.messages = [
                {"role": "user", "content": "Đáp án là gì?", "at": submitted_at + 1},
                {"role": "assistant", "content": "Lời giải đang khóa.", "at": submitted_at + 2},
            ]
            s.commit()
        self.run_job()
        messages = main.get_thread("test", self.user)["messages"]
        self.assertEqual([m["role"] for m in messages], ["assistant", "user", "assistant"])
        self.assertEqual((messages[0]["submission_report"], messages[0]["at"]), (sid, submitted_at))

    def test_clear_timestamp_filters_reports_and_blocks_late_old_feedback(self):
        finished = self.judged("AC")
        self.run_job()
        old = self.judged("AC")
        self.assertEqual(len(main.get_thread("test", self.user)["messages"]), 2)

        cleared = main.clear_thread("test", self.user)["cleared_at"]
        self.assertGreater(cleared, 0)
        with db.SessionLocal() as s:
            thread = s.get(db.Thread, self.thread.id)
            self.assertEqual((thread.cleared_at, thread.hint_level), (cleared, 0))
            # Even a stale report entry must be filtered by submission creation time.
            thread.messages = [{"submission_report": finished, "at": cleared + 1}]
            s.commit()
        self.assertEqual(main.get_thread("test", self.user)["messages"], [])

        self.run_job()
        self.assertIsNotNone(self.get(old)["feedback"]["report"])
        self.assertEqual(main.get_thread("test", self.user)["messages"], [])
        new = self.judged("AC")
        self.run_job()
        thread = main.get_thread("test", self.user)
        self.assertEqual(thread["cleared_at"], cleared)
        self.assertEqual([m["submission_report"] for m in thread["messages"]], [new])

    def test_nullable_feedback_migration_preserves_existing_submission(self):
        sid = self.add_submission(status="done", verdict="AC")
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE submissions DROP COLUMN feedback"))
        db.init_db()
        db.init_db()
        columns = [c for c in inspect(db.engine).get_columns("submissions") if c["name"] == "feedback"]
        self.assertEqual(len(columns), 1)
        self.assertTrue(columns[0]["nullable"])
        self.assertEqual(self.get(sid)["verdict"], "AC")
        self.assertIsNone(self.get(sid)["feedback"])

    def test_level_summary_matches_assess_and_is_read_only(self):
        self.assertFalse(learner.level_summary(self.user.id)["confident"])
        for index in range(4):
            self.add_submission(status="done", verdict="WA", created_at=index + 1)
        self.assertFalse(learner.level_summary(self.user.id)["confident"])
        sid = self.add_submission(status="done", verdict="WA", created_at=5)
        result = self.get(sid)
        self.assertEqual(result["learner_before"]["n_obs"], 4)
        summary = learner.level_summary(self.user.id)
        self.assertEqual(result["learner"], summary)
        self.assertTrue(summary["confident"])
        self.assertIn(summary["level"], {"L1", "L2", "L3", "L4"})
        assessed = learner.assess(self.user.id)
        self.assertEqual((summary["theta"], summary["level"]), (assessed["theta"], assessed["level"]))
        self.add_submission(status="done", verdict="WA", created_at=6)
        self.assertEqual(self.get(sid)["learner"]["n_obs"], 5)
        self.assertFalse(learner.DECISIONS.exists())

    def test_summary_failure_preserves_verdict_and_queued_summary_is_null(self):
        sid = self.add_submission()
        self.assertIsNone(self.get(sid)["learner"])
        sid = self.judged("AC")
        with patch.object(learner, "level_summary", side_effect=RuntimeError("fixture")):
            with self.assertLogs(level="ERROR"):
                result = self.get(sid)
        self.assertEqual(result["verdict"], "AC")
        self.assertIsNone(result["learner"])
        self.assertIsNone(result["learner_before"])

    def test_ac_and_ce_do_not_generate_hints(self):
        with patch.object(hint, "generate") as generate:
            ac = self.judged("AC")
            self.run_job()
            self.assertEqual(self.get(ac)["feedback"]["status"], "none")
            sid = self.add_submission()
            with patch.object(judge, "run_operation", return_value={"compileError": "fixture"}):
                judge.judge_submission(sid)
            self.run_job()
            self.assertEqual(self.get(sid)["feedback"]["status"], "none")
        generate.assert_not_called()
        self.assertTrue(feedback._jobs.empty())

    def test_auto_wa_keeps_thread_and_policy_log_unchanged(self):
        sid = self.judged("WA")
        self.assertEqual(self.get(sid)["feedback"]["status"], "pending")
        before = policy_log.LOG.read_bytes()
        row = json.loads(before)
        self.assertEqual(
            (row["policy_name"], row["executed_action"], row["shown_to_learner"]), ("none_guard", 0, False)
        )
        meta = {"served_by": f"m2:{MODEL_ID}", "fallback_reason": None, "latency_s": 0.1}
        with patch.object(hint, "generate", return_value=("Kiểm tra điều kiện biên.", meta)) as generate:
            self.run_job()
        self.assertEqual(generate.call_args.args[4], 1)
        self.assertEqual(generate.call_args.kwargs["submission"].id, sid)
        result = self.get(sid)
        self.assertEqual((result["verdict"], result["feedback"]["status"]), ("WA", "ready"))
        self.assertEqual(result["feedback"]["hint"], "Kiểm tra điều kiện biên.")
        self.assertEqual(before, policy_log.LOG.read_bytes())
        with db.SessionLocal() as s:
            thread = s.get(db.Thread, self.thread.id)
            self.assertEqual(thread.hint_level, 2)
            self.assertEqual(thread.messages[:-1], self.thread.messages)
            self.assertEqual(thread.messages[-1]["submission_report"], sid)
        (row,) = self.trajectories()
        self.assertEqual(row["task"]["kind"], "hint_m2_auto")
        self.assertEqual(row["request_origin"], "system_auto_after_submit")
        self.assertTrue(row["exclude_from_ope"])

    def test_busy_queue(self):
        for i in range(20):
            feedback._jobs.put_nowait((str(i), 0))
        self.assertEqual(self.get(self.judged("WA"))["feedback"]["status"], "skipped_busy")
        self.assertEqual(feedback._jobs.qsize(), 20)

    def test_hourly_limit(self):
        for _ in range(20):
            self.add_submission(
                status="done", verdict="WA", finished_at=time.time(), feedback=feedback.result("ready")
            )
        sid = self.judged("WA")
        self.assertEqual(self.get(sid)["feedback"]["status"], "skipped_limit")
        self.assertTrue(feedback._jobs.empty())

    def test_model_error_preserves_judging_and_failed_fallback_provenance(self):
        sid = self.judged("WA")
        meta = {"served_by": "fallback:agent", "fallback_reason": "m2_error", "latency_s": 0.1}
        with (
            patch.object(hint, "generate", return_value=(None, meta)),
            patch.object(agent, "run", return_value=None),
        ):
            self.run_job()
        result = self.get(sid)
        self.assertEqual(
            (result["status"], result["verdict"], result["feedback"]["status"]), ("done", "WA", "error")
        )
        self.assertEqual(result["feedback"]["fallback_reason"], "m2_error")

    def test_exception_in_generation_preserves_judging(self):
        sid = self.judged("WA")
        with patch.object(hint, "generate", side_effect=OSError("fixture")), self.assertLogs(level="ERROR"):
            self.run_job()
        self.assertEqual(self.get(sid)["feedback"]["status"], "error")
        self.assertEqual(self.get(sid)["verdict"], "WA")

    def test_switch_and_stale_job(self):
        sid = self.judged("WA")
        db.set_setting("auto_feedback", "0")
        with patch.object(hint, "generate") as generate:
            self.run_job()
            self.assertEqual(self.get(sid)["feedback"]["status"], "none")
            self.assertEqual(self.get(self.judged("WA"))["feedback"]["status"], "none")
            db.set_setting("auto_feedback", "1")
            sid = self.judged("WA")
            with db.SessionLocal() as s:
                sub = s.get(db.Submission, sid)
                sub.status = "queued"
                sub.feedback = None
                s.commit()
            self.run_job()
        generate.assert_not_called()
        self.assertIsNone(self.get(sid)["feedback"])

    def test_auto_prompt_uses_its_own_result_and_public_examples_only(self):
        db.set_setting("hint_model", MODEL_ID)
        sid = self.judged("WA")
        self.add_submission(status="done", verdict="AC", passed=99, total=99)
        judge_mock = Mock(return_value={"results": [{"id": "0", "verdict": "WA", "stdout": "public actual"}]})
        model = Mock(side_effect=['{"status": "ok"}', '{"status": "ok", "hint": "Kiểm tra dữ liệu mẫu."}'])
        with (
            patch.object(hint, "controller_status", return_value={MODEL_ID: {"ready": True}}),
            patch.object(judge, "evaluate", judge_mock),
            patch.object(hint, "chat", model),
        ):
            self.run_job()
        self.assertEqual(self.get(sid)["feedback"]["status"], "ready")
        self.assertEqual(judge_mock.call_args.args[2], [("0", "public input", "public output")])
        for call in model.call_args_list:
            prompt = call.args[2][1]["content"]
            self.assertIn("WA, passed 0/1 tests, first failing hidden test #1", prompt)
            self.assertIn("public input", prompt)
            self.assertNotIn("SECRET_HIDDEN_", prompt)
            self.assertNotIn("99/99", prompt)

    def test_hint_generation_classifies_observed_results(self):
        db.set_setting("hint_model", MODEL_ID)
        model_id = f"m2:{MODEL_ID}"
        cases = [
            ({MODEL_ID: {"ready": True}}, '{"status":"ok","hint":"mẫu"}', model_id, None),
            (
                {MODEL_ID: {"ready": True}},
                '{"status":"insufficient_evidence"}',
                model_id,
                "insufficient_evidence_shown",
            ),
            ({MODEL_ID: {"ready": True}}, OSError("network"), "fallback:agent", "m2_error"),
            ({MODEL_ID: {"ready": False}}, "", "fallback:agent", "m2_not_ready"),
            ({}, "", "fallback:agent", "m2_unavailable"),
        ]
        for status, output, served, reason in cases:
            with self.subTest(reason=reason):
                emit = Mock()
                with (
                    patch.object(hint, "controller_status", return_value=status),
                    patch.object(hint, "evidence", return_value=(None, "null")),
                    patch.object(hint, "chat", side_effect=['{"status":"ok"}', output]) as model,
                ):
                    text, meta = hint.answer(
                        self.user, self.problem, "code", "python3", 1, "hoc", emit, lambda: "Trợ lý chung"
                    )
                self.assertTrue(text)
                self.assertEqual((meta["served_by"], meta["fallback_reason"]), (served, reason))
                emit.assert_any_call("hint_source", hint.source(meta))
                if reason in ("m2_not_ready", "m2_unavailable"):
                    model.assert_not_called()
                if reason == "m2_not_ready":
                    emit.assert_any_call("hint_status", {"m3_loading": True})
                row = self.trajectories()[-1]
                self.assertEqual(row["request_origin"], "student_requested")
                self.assertEqual((row["meta"]["served_by"], row["meta"]["fallback_reason"]), (served, reason))

    def test_requested_sse_and_statistics_use_mock_generate(self):
        cases = [
            ("Gợi ý mẫu", f"m2:{MODEL_ID}", None),
            ("Chưa đủ bằng chứng", f"m2:{MODEL_ID}", "insufficient_evidence_shown"),
            (None, "fallback:agent", "m2_error"),
            (None, "fallback:agent", "m2_not_ready"),
        ]

        for text, served, reason in cases:
            meta = {"served_by": served, "fallback_reason": reason, "latency_s": 0.1}
            with (
                patch.object(hint, "generate", return_value=(text, meta)),
                patch.object(agent, "run", return_value="Dùng trợ lý chung"),
                patch.object(main.limits, "hit"),
                patch.object(main, "StreamingResponse", side_effect=lambda body, **kwargs: body),
            ):
                response = main.chat(
                    self.problem.slug,
                    main.ChatReq(message="Gợi ý", hint_level=2, hint_request=True),
                    self.user,
                )
                stream = "".join(response)
            self.assertIn("event: hint_source", stream)
            self.assertIn("event: message", stream)
            row = self.trajectories()[-1]
            self.assertEqual((row["meta"]["served_by"], row["meta"]["fallback_reason"]), (served, reason))
        path = self.path / "admin_data" / "trajectories"
        path.mkdir(parents=True)
        for file in self.path.glob("????-??-??.jsonl"):
            (path / file.name).write_bytes(file.read_bytes())
        stats = admin.hint_stats()
        self.assertEqual(stats["served_by"], {f"m2:{MODEL_ID}": 2, "fallback:agent": 2})
        self.assertEqual(
            stats["fallback_reason"],
            {"none": 1, "insufficient_evidence_shown": 1, "m2_error": 1, "m2_not_ready": 1},
        )
        self.assertNotIn("Gợi ý mẫu", json.dumps(stats, ensure_ascii=False))

    def test_status_cached_for_ten_seconds(self):
        db.set_setting("hint_model", MODEL_ID)
        with (
            patch.object(
                hint, "ctl", side_effect=[{MODEL_ID: {"ready": False}}, {MODEL_ID: {"ready": True}}]
            ) as ctl,
            patch.object(hint.time, "monotonic", side_effect=[0, 1, 9, 11, 11]),
        ):
            self.assertTrue(hint.loading())
            self.assertTrue(hint.loading())
            self.assertFalse(hint.loading())
        self.assertEqual(ctl.call_count, 2)


if __name__ == "__main__":
    unittest.main()
