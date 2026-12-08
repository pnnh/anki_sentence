import io
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import audit_pilot as audit
from pack_patterns import LABELS, MAX_WORDS


class AuditProtectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.run = self.root / "data/review_35b/test"
        self.out = self.root / "reports/test"
        self.run.mkdir(parents=True)
        source = self.root / "data/sentences_polished/test.jsonl"
        source.parent.mkdir(parents=True)
        (self.root / "data/packs/final").mkdir(parents=True)
        self.rec = {"audit_id": 1, "uid": "test-123", "en": "Can you help me now?", "zh": "现在能帮我吗？",
                    "scene": "test", "scene_zh": "测试", "micro_zh": "求助", "max_words": 16,
                    "learning_target": "Everyday communication", "source": "data/sentences_polished/test.jsonl",
                    "sample_kind": "focused_base"}
        source.write_text(json.dumps(self.rec) + "\n", encoding="utf-8")
        self.stack = ExitStack()
        for name, value in (("ROOT", self.root), ("RUN", self.run), ("REPORT", self.out)):
            self.stack.enter_context(mock.patch.object(audit, name, value))
        self.stack.enter_context(mock.patch("builtins.print"))
        self.stack.enter_context(mock.patch.object(audit.time, "sleep"))
        audit.append(self.run / "input.jsonl", self.rec)
        self.baseline = {**audit.binding(), "review_kind": "focused", "input_sha256": audit.digest(self.run / "input.jsonl"),
                         "protected_sha256": {self.rec["source"]: audit.digest(source)}}
        self.save_baseline()

    def tearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def save_baseline(self):
        (self.run / "baseline.json").write_text(json.dumps(self.baseline), encoding="utf-8")

    def reply(self, **updates):
        return {"id": 1, "status": "unchanged", "en": self.rec["en"], "issues": [], "reason": "原文正确。", **updates}

    def review(self, **updates):
        checks = audit.candidate_checks(self.rec, self.rec["en"])
        return {"audit_id": 1, "uid": self.rec["uid"], "old_en": self.rec["en"], "candidate_en": self.rec["en"],
                "status": "unchanged", "issues": [], "reason": "原文正确。", "model": audit.MODEL, "attempt": 1,
                "candidate_checks": checks, "baseline_checks": checks, **updates}

    def decision(self, **updates):
        return {"audit_id": 1, "uid": self.rec["uid"], "decision": "keep_original", "model_assessment": "correct",
                "final_en": self.rec["en"], "review_reason": "保留原文。", "change_kind": "none", **updates}

    def responder(self, replies=None, error=None):
        def respond(req, **kwargs):
            url = req if isinstance(req, str) else req.full_url
            if url.endswith("/api/tags"):
                return io.BytesIO(json.dumps({"models": [{"name": audit.MODEL, "digest": "test"}]}).encode())
            if error:
                raise error
            return io.BytesIO(json.dumps({"message": {"content": json.dumps({"reviews": replies})}}).encode())
        return respond

    def ready_report(self, decision=None):
        audit.write_new(self.run / "run.json", audit.run_configuration(self.baseline, "test"))
        audit.append(self.run / "model_reviews.jsonl", self.review())
        audit.append(self.run / "review_decisions.jsonl", decision or self.decision())

    def test_reply_rejects_boolean_id_and_unchanged_revision(self):
        self.assertEqual(audit.validate_reply(self.reply(id=True), self.rec), "missing_or_wrong_id")
        self.assertEqual(audit.validate_reply(self.reply(status="revise"), self.rec), "revision_is_unchanged")

    def test_directory_binding_checked_before_network(self):
        self.baseline["report_dir"] = "reports/other"
        self.save_baseline()
        with mock.patch.object(audit.request, "urlopen") as network, self.assertRaises(SystemExit):
            audit.audit()
        network.assert_not_called()

    def test_legacy_run_refused(self):
        del self.baseline["run_dir"]
        self.save_baseline()
        with self.assertRaises(SystemExit):
            audit.read_snapshot()

    def test_input_and_protected_hashes_checked(self):
        source = self.root / self.rec["source"]
        source.write_text("changed", encoding="utf-8")
        with self.assertRaises(SystemExit):
            audit.read_snapshot()

    def test_duplicate_input_rejected_even_with_matching_hash(self):
        audit.append(self.run / "input.jsonl", self.rec)
        self.baseline["input_sha256"] = audit.digest(self.run / "input.jsonl")
        self.save_baseline()
        with self.assertRaises(SystemExit):
            audit.read_snapshot()

    def test_saved_reviews_revalidated(self):
        for updates in ({"old_en": "wrong"}, {"status": "revise"}, {"issues": ["invalid"]},
                        {"candidate_checks": ["fake"]}, {"audit_id": True}, {"reason": ""}):
            with self.subTest(updates=updates):
                (self.run / "model_reviews.jsonl").write_text(json.dumps(self.review(**updates)) + "\n", encoding="utf-8")
                with self.assertRaises(SystemExit):
                    audit.read_models([self.rec])

    def test_duplicate_saved_reviews_rejected(self):
        for _ in range(2):
            audit.append(self.run / "model_reviews.jsonl", self.review())
        with self.assertRaises(SystemExit):
            audit.read_models([self.rec])

    def test_failures_are_terminal_across_reruns(self):
        with mock.patch.object(audit.request, "urlopen", side_effect=self.responder(error=TimeoutError())) as network:
            with self.assertRaises(SystemExit):
                audit.audit()
            self.assertEqual(network.call_count, 4)
        self.assertEqual(audit.read_attempts([self.rec])[0][1], 3)
        self.assertEqual(len(audit.load(self.run / "model_failures.jsonl")), 1)
        with mock.patch.object(audit.request, "urlopen") as network, self.assertRaises(SystemExit):
            audit.audit()
        network.assert_not_called()

    def test_interruption_uses_request_budget(self):
        with mock.patch.object(audit.request, "urlopen", side_effect=self.responder(error=KeyboardInterrupt())):
            with self.assertRaises(KeyboardInterrupt):
                audit.audit()
        self.assertEqual(audit.read_attempts([self.rec])[0][1], 1)
        with mock.patch.object(audit.request, "urlopen", side_effect=self.responder(error=TimeoutError())) as network:
            with self.assertRaises(SystemExit):
                audit.audit()
            self.assertEqual(network.call_count, 3)
        self.assertEqual(audit.read_attempts([self.rec])[0][1], 3)

    def test_third_interrupted_request_becomes_terminal_without_network(self):
        audit.write_new(self.run / "run.json", audit.run_configuration(self.baseline, "test"))
        for i in range(1, 4):
            audit.append(self.run / "attempts.jsonl", {"ids": [1], "phase": "started", "request_id": i})
        with mock.patch.object(audit.request, "urlopen") as network, self.assertRaises(SystemExit):
            audit.audit()
        network.assert_not_called()
        self.assertEqual(len(audit.load(self.run / "model_failures.jsonl")), 1)

    def test_partial_batch_does_not_retry_completed_item(self):
        second = {**self.rec, "audit_id": 2, "uid": "test-456"}
        audit.append(self.run / "input.jsonl", second)
        self.baseline["input_sha256"] = audit.digest(self.run / "input.jsonl")
        self.save_baseline()
        with mock.patch.object(audit.request, "urlopen", side_effect=self.responder(replies=[self.reply()])) as network:
            with self.assertRaises(SystemExit):
                audit.audit()
        chat_calls = [c.args[0] for c in network.call_args_list if not isinstance(c.args[0], str)]
        requested = [json.loads(c.data)["messages"][1]["content"].split("Cards:\n")[-1] for c in chat_calls]
        self.assertEqual([[r["id"] for r in json.loads(text)] for text in requested], [[1, 2], [2], [2]])
        self.assertEqual([r["audit_id"] for r in audit.load(self.run / "model_reviews.jsonl")], [1])
        self.assertEqual([r["audit_id"] for r in audit.load(self.run / "model_failures.jsonl")], [2])

    def test_successful_run_is_not_repeated(self):
        with mock.patch.object(audit.request, "urlopen", side_effect=self.responder(replies=[self.reply()])):
            audit.audit()
        with mock.patch.object(audit.request, "urlopen") as network:
            audit.audit()
        network.assert_not_called()
        self.assertEqual(len(audit.load(self.run / "model_reviews.jsonl")), 1)

    def test_unknown_and_duplicate_model_ids_use_bounded_retry(self):
        for replies in ([self.reply(id=2)], [self.reply(), self.reply()]):
            with self.subTest(replies=replies):
                with mock.patch.object(audit.request, "urlopen", side_effect=self.responder(replies=replies)):
                    with self.assertRaises(SystemExit):
                        audit.audit()
                self.assertFalse((self.run / "model_reviews.jsonl").exists())
                for name in ("attempts.jsonl", "model_failures.jsonl", "run.json"):
                    (self.run / name).unlink()

    def test_report_publishes_complete_directory_once(self):
        self.ready_report()
        audit.report()
        self.assertTrue((self.out / "review.html").is_file())
        self.assertTrue((self.out / "summary.json").is_file())
        self.assertTrue((self.out / "shadow/base/test.jsonl").is_file())
        self.assertTrue((self.out / "new_collisions.json").is_file())
        self.assertFalse((self.run / "new_collisions.json").exists())
        before = audit.digest(self.out / "summary.json")
        with self.assertRaises(SystemExit):
            audit.report()
        self.assertEqual(before, audit.digest(self.out / "summary.json"))

    def test_failed_report_has_no_partial_publication(self):
        self.ready_report()
        with mock.patch.object(audit, "build_report", side_effect=RuntimeError("test failure")):
            with self.assertRaises(RuntimeError):
                audit.report()
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.out.parent.iterdir()), [])

    def test_decisions_checked_before_publication(self):
        self.ready_report(self.decision(audit_id=True))
        with self.assertRaises(SystemExit):
            audit.report()
        self.assertFalse(self.out.exists())

    def test_concurrent_worker_refused_before_network(self):
        with audit.execution_lock(), mock.patch.object(audit.request, "urlopen") as network:
            with self.assertRaises(SystemExit):
                audit.audit()
        network.assert_not_called()

    def test_saved_configuration_checked_before_network(self):
        config = audit.run_configuration(self.baseline, "test")
        config["prompt"] = "different"
        audit.write_new(self.run / "run.json", config)
        with mock.patch.object(audit.request, "urlopen") as network, self.assertRaises(SystemExit):
            audit.audit()
        network.assert_not_called()

    def test_atomic_new_file_does_not_overwrite(self):
        path = self.run / "new.json"
        audit.write_new(path, {"before": True})
        before = audit.digest(path)
        with self.assertRaises(FileExistsError):
            audit.write_new(path, {"after": True})
        self.assertEqual(before, audit.digest(path))


class PrepareScanTests(unittest.TestCase):
    DEFAULT_TARGET = "忠实表达日常交际含义；无必需语法或词组目标。"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.run = self.root / "data/review_35b/scan_test"
        self.run.mkdir(parents=True)
        self.out = self.root / "reports/scan_run"
        self.scan = self.root / "reports/scan_20261208"
        self.scan.mkdir(parents=True)
        self.base_dir = self.root / "data/sentences_polished"
        self.pack_dir = self.root / "data/packs/final"
        self.base_dir.mkdir(parents=True)
        self.pack_dir.mkdir(parents=True)
        (self.root / "config").mkdir()
        (self.root / "scripts").mkdir()
        self.base_rows = [{"uid": f"scene-{i:03d}", "zh": f"测试句子{i}", "en": f"Can you help me now {i}?",
                           "scene": "scene_test", "scene_zh": "测试场景", "micro_zh": "测试", "phase": 1}
                          for i in range(199)]
        self.pack_rows = [{"uid": "pack-001", "zh": "如果下雨，我们就待在家里。",
                           "en": "If it rains, we'll stay home.", "scene": "grammar_first",
                           "scene_zh": "语法补充", "micro_zh": "条件句", "phase": 3,
                           "pack": "grammar", "pattern": "first_conditional"}]
        self.write_sources()
        self.sample = self.make_sample()
        self.summary = {"sample_proposed": True, "no_model_calls": True, "no_anki_access": True,
                        "formal_inputs_read_only": True, "seed": 20261208, "sample_size": len(self.sample),
                        "counts": {"sample": len(self.sample), "eligible": 5442, "previously_reviewed": 250}}
        self.write_evidence()
        self.stack = ExitStack()
        for name, value in (("ROOT", self.root), ("RUN", self.run), ("REPORT", self.out)):
            self.stack.enter_context(mock.patch.object(audit, name, value))
        self.stack.enter_context(mock.patch("builtins.print"))
        self.stack.enter_context(mock.patch.object(audit.subprocess, "check_output", return_value="test\n"))

    def tearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def write_sources(self):
        for path, rows in ((self.base_dir / "test.jsonl", self.base_rows),
                           (self.pack_dir / "grammar.jsonl", self.pack_rows)):
            path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    def make_sample(self):
        rows = []
        for rec in self.base_rows:
            rows.append({**rec, "source": "data/sentences_polished/test.jsonl", "source_kind": "base",
                         "sample_kind": "base_risk", "max_words": 16, "learning_target": self.DEFAULT_TARGET,
                         "selection_stratum": "base_signal", "risk_reasons": []})
        for rec in self.pack_rows:
            rows.append({**rec, "source": "data/packs/final/grammar.jsonl", "source_kind": "pack",
                         "sample_kind": "pack_risk", "max_words": MAX_WORDS[rec["pack"]],
                         "learning_target": LABELS[rec["pattern"]], "selection_stratum": "pack_compound",
                         "risk_reasons": ["negation_or_condition"]})
        for audit_id, rec in enumerate(rows, 1):
            rec["audit_id"] = audit_id
        return rows

    def write_evidence(self):
        (self.root / "data/sentence_overrides.json").write_text("{}", encoding="utf-8")
        (self.root / "data/packs/overrides.json").write_text("{}", encoding="utf-8")
        (self.root / "config/scenes.toml").write_text("", encoding="utf-8")
        (self.root / "data/imported.json").write_text("{}", encoding="utf-8")
        (self.root / "scripts/pack_patterns.py").write_text("placeholder", encoding="utf-8")
        for name, uid in (("pilot_20261120", "old-pilot"), ("focused_20261120_01", "old-focused")):
            path = self.root / "data/review_35b" / name / "input.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"uid": uid}) + "\n", encoding="utf-8")
        approval = self.root / "data/review_35b/merge_20261120_02"
        approval.mkdir(parents=True)
        (approval / "approval.json").write_text(json.dumps({"items": [{
            "kind": "chinese_rewrite_new_uid", "uid": "courier-91fe2e1627",
            "new_uid": "courier-b2f830678a"}]}), encoding="utf-8")

    def write_scan(self, sample=None, summary=None):
        sample_path = self.scan / "proposed_sample.jsonl"
        sample_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (sample or self.sample)),
                               encoding="utf-8")
        (self.scan / "summary.json").write_text(json.dumps(summary or self.summary), encoding="utf-8")
        return sample_path, (self.scan / "summary.json"), audit.digest(sample_path)

    def prepare(self, sample=None, summary=None, sha=None):
        sample_path, summary_path, digest = self.write_scan(sample, summary)
        return audit.prepare_scan(sample_path, summary_path, sha or digest)

    def test_prepare_scan_builds_bound_snapshot(self):
        self.prepare()
        rows = audit.load(self.run / "input.jsonl")
        baseline = json.loads((self.run / "baseline.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 200)
        self.assertEqual(baseline["run_dir"], "data/review_35b/scan_test")
        self.assertEqual(baseline["report_dir"], "reports/scan_run")
        self.assertEqual(baseline["review_kind"], "focused")
        self.assertEqual(baseline["sample_kinds"], {"base_risk": 199, "pack_risk": 1})
        self.assertEqual(baseline["input_sha256"], audit.digest(self.run / "input.jsonl"))
        self.assertEqual(baseline["sample_sha256"], audit.digest(self.scan / "proposed_sample.jsonl"))
        self.assertTrue(baseline["protected_sha256"])
        self.assertEqual(audit.read_snapshot()[0], rows)

    def test_prepare_scan_requires_confirmed_hash(self):
        with self.assertRaises(SystemExit):
            self.prepare(sha="0" * 64)
        self.assertFalse((self.run / "input.jsonl").exists())
        self.assertFalse((self.run / "baseline.json").exists())

    def test_prepare_scan_rejects_formal_drift(self):
        self.base_rows[5]["en"] = "Changed after the scan."
        self.write_sources()
        with self.assertRaises(SystemExit):
            self.prepare()
        self.assertFalse((self.run / "baseline.json").exists())

    def test_prepare_scan_rejects_previous_review_or_rekey(self):
        sample = [dict(r) for r in self.sample]
        sample[0]["uid"] = "old-pilot"
        with self.assertRaises(SystemExit):
            self.prepare(sample=sample)
        sample[0]["uid"] = "courier-b2f830678a"
        with self.assertRaises(SystemExit):
            self.prepare(sample=sample)

    def test_prepare_scan_rejects_wrong_pack_rules_and_late_phase(self):
        for update in ({"max_words": 17}, {"learning_target": "wrong"}, {"phase": 7}):
            with self.subTest(update=update):
                sample = [dict(r) for r in self.sample]
                sample[-1].update(update)
                if update == {"phase": 7}:
                    self.pack_rows[0]["phase"] = 7
                    self.write_sources()
                with self.assertRaises(SystemExit):
                    self.prepare(sample=sample)
                self.pack_rows[0]["phase"] = 3
                self.write_sources()
        self.assertFalse((self.run / "input.jsonl").exists())

    def test_prepare_scan_requires_empty_run_and_new_report(self):
        (self.run / "leftover.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.prepare()
        (self.run / "leftover.txt").unlink()
        self.out.mkdir(parents=True)
        with self.assertRaises(SystemExit):
            self.prepare()
        self.assertFalse((self.run / "input.jsonl").exists())

    def test_prepare_scan_rejects_sample_outside_reports(self):
        sample_path, summary_path, digest = self.write_scan()
        moved = self.root / "data/proposed_sample.jsonl"
        moved.write_bytes(sample_path.read_bytes())
        with self.assertRaises(SystemExit):
            audit.prepare_scan(moved, summary_path, digest)
        self.assertFalse((self.run / "baseline.json").exists())


if __name__ == "__main__":
    unittest.main()
