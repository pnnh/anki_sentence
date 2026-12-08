"""只运行临时 fixture；绝不执行真实库扫描、模型或 Anki 操作。"""

import copy
import hashlib
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scan_review as scan


def card(uid="base-test", kind="base", zh="请坐。", en="Please sit down.", scene="test"):
    row = {"uid": uid, "scene": scene, "scene_zh": "测试场景", "micro": "test",
           "micro_zh": "测试情境", "zh": zh, "en": en, "phase": 1 if kind == "base" else 3,
           "source_kind": kind, "source": f"data/{'sentences_polished' if kind == 'base' else 'packs/final'}/{scene}.jsonl"}
    if kind == "pack":
        row.update(pack="grammar", pattern="first_conditional", tags=["pack::grammar"])
    return row


def scanned(row, signals=()):
    return {**row, "signals": list(signals), "signal_evidence": {}, "previously_reviewed": False,
            "selection_stratum": f"{row['source_kind']}_signal" if signals else f"{row['source_kind']}_no_signal"}


class RuleTests(unittest.TestCase):
    def signals(self, **kwargs):
        return scan.detect_signals(card(**kwargs))

    def test_question_function_positive_and_negative(self):
        self.assertIn("question_function_mismatch", self.signals(zh="你去吗？", en="You are going.")[0])
        for en in ("Are you going?", "Are you going？"):
            self.assertNotIn("question_function_mismatch", self.signals(zh="你去吗？", en=en)[0])
        self.assertNotIn("question_function_mismatch", self.signals(zh="请走吧。", en="Please go.")[0])

    def test_comma_narrow_positive(self):
        for en in ("I was tired, he left early.", "I asked if he left, he said yes.",
                   "The package arrived, I was out.", "I’m tired, he’s late."):
            with self.subTest(en=en):
                self.assertIsNotNone(scan.comma_evidence(en))

    def test_comma_subordinate_connectors_addresses_and_phrases_excluded(self):
        for en in (
            "If he left, I will call him.", "After he left, I went home.",
            "Before you go, I need help.", "Although I was tired, I went home.",
            "I was tired, but he was fine.", "I went home, and he left.",
            "I was tired, so I went home.", "I was tired, or I was hungry.",
            "I was tired, because I worked late.", "John, I need help.",
            "Hello, I am ready.", "In the morning, I went home.",
            "I am ready, John.", "I asked him, about the booking.",
            "I was tired, I went home, he stayed.", "I was tired. I left, he stayed.",
            "I am ready, right?", "I am ready, aren't I?",
        ):
            with self.subTest(en=en):
                self.assertIsNone(scan.comma_evidence(en))

    def test_wh_confirmation_only_ranking(self):
        for zh in ("为什么走？", "哪边？", "怎么走？", "多久？", "多少？", "你去吗？", "去吧？"):
            signals, evidence = self.signals(zh=zh, en="Could you tell me?")
            self.assertIn("wh_or_confirmation", signals)
            self.assertNotIn("question_function_mismatch", signals)
            self.assertIn("不要求", evidence["wh_or_confirmation"]["note"])
        self.assertNotIn("wh_or_confirmation", self.signals(zh="吧台在左边。", en="The bar is on the left.")[0])

    def test_negation_normalizes_apostrophes_and_does_not_assert_missing(self):
        for apostrophe in ("'", "’", "‘", "ʼ", "＇"):
            signals, evidence = self.signals(zh="我不知道。", en=f"I don{apostrophe}t know.")
            self.assertIn("negation_or_condition", signals)
            self.assertIn("don't", evidence["negation_or_condition"]["en_tokens"])
            self.assertFalse(evidence["negation_or_condition"]["surface_marker_presence_differs"])
        for en in ("I avoid crowds.", "Can you include fewer chopsticks?", "I refuse to go.", "Please leave before noon."):
            signals, evidence = self.signals(zh="不要这样。", en=en)
            self.assertIn("negation_or_condition", signals)
            self.assertTrue(evidence["negation_or_condition"]["surface_marker_presence_differs"])
            self.assertFalse(evidence["negation_or_condition"]["semantic_mismatch_asserted"])
        self.assertIn("negation_or_condition", self.signals(zh="如果下雨就等。", en="If it rains, wait.")[0])
        self.assertIn("negation_or_condition", self.signals(zh="请坐。", en="Never stand here.")[0])

    def test_roles_number_and_time_are_clues(self):
        signals, evidence = self.signals(zh="明天帮我带两本书。", en="Bring me two books tomorrow.")
        self.assertIn("speaker_or_object", signals)
        self.assertIn("number_or_time", signals)
        self.assertEqual(evidence["speaker_or_object"]["zh_tokens"], ["帮", "带"])
        self.assertNotIn("speaker_or_object", self.signals()[0])
        self.assertNotIn("number_or_time", self.signals()[0])

    def test_base_actual_reverted_requires_valid_raw_patch_and_current(self):
        row = card(en="I was tired.")
        raw = dict(row)
        patch = {"uid": row["uid"], "zh": row["zh"], "old_en": raw["en"], "new_en": "I felt tired."}
        signals, evidence = scan.detect_signals(row, raw, patch)
        self.assertIn("actual_reverted", signals)
        self.assertTrue(evidence["actual_reverted"]["patch_raw_validated"])
        self.assertNotIn("actual_reverted", scan.detect_signals({**row, "en": patch["new_en"]}, raw, patch)[0])
        self.assertNotIn("actual_reverted", scan.detect_signals(row, raw, {**patch, "new_en": patch["old_en"]})[0])
        with self.assertRaises(scan.ScanError):
            scan.detect_signals(row, raw, {**patch, "old_en": "Unrelated old English."})
        with self.assertRaises(scan.ScanError):
            scan.detect_signals(row, {**raw, "uid": "other"}, patch)
        self.assertNotIn("actual_reverted", scan.detect_signals({**row, "polish_reverted": True})[0])

    def test_manual_override_never_claims_current_revert_failure(self):
        row = card(en="I was tired.")
        patch = {"uid": row["uid"], "zh": row["zh"], "old_en": row["en"], "new_en": "I felt tired."}
        signals, _ = scan.detect_signals(row, row, patch, override=row["en"])
        self.assertIn("manual_override", signals)
        self.assertIn("historical_reverted", signals)
        self.assertNotIn("actual_reverted", signals)
        for flag in ("polish_reverted", "prior_polish_reverted"):
            pack = {**card(kind="pack"), flag: True}
            self.assertIn("actual_reverted", scan.detect_signals(pack)[0])
            signals, evidence = scan.detect_signals({**pack, "manual_override": True})
            self.assertIn("historical_reverted", signals)
            self.assertNotIn("actual_reverted", signals)
            self.assertIn("不声称当前", evidence["historical_reverted"]["note"])
        changed = {**row, "en": "I feel tired now.", "manual_override": True}
        self.assertNotIn("historical_reverted", scan.detect_signals(changed, row, patch)[0])
        history_signals, _ = scan.detect_signals({**changed, "prior_polish_reverted": True}, row, patch)
        self.assertIn("historical_reverted", history_signals)
        self.assertNotIn("actual_reverted", history_signals)
        for flag in ("manual_override", "polish_reverted", "prior_polish_reverted"):
            with self.assertRaises(scan.ScanError):
                scan.detect_signals({**row, flag: "false"})
        with self.assertRaises(scan.ScanError):
            scan.detect_signals(row, override="Different intended English.")


class SamplingTests(unittest.TestCase):
    def pool(self):
        rows = []
        for kind, scenes, per_scene in (("base", 20, 20), ("pack", 24, 12)):
            for s in range(scenes):
                for i in range(per_scene):
                    signals = ["speaker_or_object", "negation_or_condition"] if i < per_scene - 4 else []
                    if i == 0:
                        signals.append("comma_clause_candidate")
                    rows.append(scanned(card(uid=f"{kind}-{s:02}-{i:02}", kind=kind, scene=f"{kind}_{s}"), signals))
        return rows

    def test_default_quotas_unique_deterministic_and_caps(self):
        rows = self.pool()
        before = copy.deepcopy(rows)
        sample, quotas = scan.propose_sample(rows)
        second, _ = scan.propose_sample(list(reversed(rows)))
        self.assertEqual(sample, second)
        self.assertEqual(rows, before)
        self.assertEqual(len(sample), 250)
        self.assertEqual(len({row["uid"] for row in sample}), 250)
        self.assertEqual([row["audit_id"] for row in sample], list(range(1, 251)))
        self.assertEqual(quotas["base"], {"total": 160, "risk": 128, "random": 32, "scene_cap": 12})
        self.assertEqual(quotas["pack"], {"total": 90, "risk": 72, "random": 18, "scene_cap": 5})
        kinds = scan.distribution(sample)["sample_kind"]
        self.assertEqual(kinds, {"base_random": 32, "base_risk": 128, "pack_random": 18, "pack_risk": 72})
        for kind, cap in scan.SCENE_CAPS.items():
            subset = [row for row in sample if row["source_kind"] == kind]
            self.assertLessEqual(max(scan.distribution(subset)["scene"].values()), cap)
            self.assertTrue(any(not row["signals"] for row in subset if row["sample_kind"].endswith("random")))
        self.assertTrue(any(row["signals"] for row in sample if row["sample_kind"].endswith("random")))
        for row in sample:
            self.assertEqual(row["risk_reasons"], row["signals"])
            self.assertTrue(row["learning_target"])
            self.assertEqual(row["max_words"], 16 if row["source_kind"] == "base" else 18)

    def test_exclusion_and_ineligible_phase(self):
        rows = self.pool()
        prohibited = [scanned(card(uid=uid)) for uid in (scan.OLD_UID, scan.NEW_UID, "previously-reviewed")]
        for row in prohibited:
            row["previously_reviewed"] = True
        sample, _ = scan.propose_sample(rows + prohibited)
        self.assertFalse({row["uid"] for row in sample}.intersection(row["uid"] for row in prohibited))
        with self.assertRaises(scan.ScanError):
            scan.propose_sample(rows + [{**scanned(card(uid="late")), "phase": 7}])
        with self.assertRaises(scan.ScanError):
            scan.propose_sample(rows + [scanned(card(uid=scan.NEW_UID))])

    def test_strong_priority_and_intersection_score(self):
        rows = self.pool()
        sample, _ = scan.propose_sample(rows)
        risk_ids = {row["uid"] for row in sample if row["sample_kind"].endswith("risk")}
        strong_ids = {row["uid"] for row in rows if scan.STRONG.intersection(row["signals"])}
        self.assertTrue(strong_ids <= risk_ids)
        plain = scanned(card(), ["negation_or_condition", "wh_or_confirmation", "number_or_time"])
        intersection = scanned(card(), ["negation_or_condition", "speaker_or_object", "historical_reverted"])
        self.assertGreater(scan.risk_score(intersection), scan.risk_score(plain))

    def test_impossible_quotas_fail_without_relaxing(self):
        rows = self.pool()
        with self.assertRaises(scan.ScanError):
            scan.propose_sample([{**row, "scene": "single_scene"} for row in rows])
        with self.assertRaises(scan.ScanError):
            scan.propose_sample([{**row, "signals": []} for row in rows])
        with self.assertRaises(scan.ScanError):
            scan.propose_sample(rows + [rows[0]])
        for size in (199, 301, True):
            with self.assertRaises(scan.ScanError):
                scan.propose_sample(rows, size)

    def test_all_supported_sizes_and_strong_truncation(self):
        rows = [{**row, "signals": ["comma_clause_candidate"]} for row in self.pool()]
        for size in (200, 201, 249, 250, 299, 300):
            sample, allocation = scan.propose_sample(rows, size)
            self.assertEqual(len(sample), size)
            self.assertEqual(sum(q["total"] for q in allocation.values()), size)
            self.assertLess(len(sample), len(rows))


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="test_scan_review_", dir="/private/tmp")
        self.root = Path(self.temp.name).resolve()
        (self.root / "reports").mkdir()
        self.root_patch = mock.patch.object(scan, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.create_fixture()
        self.expected = {"all": 563, "eligible": 560, "eligible_base": 360, "eligible_pack": 200, "history": 3}
        self.expected_patch = mock.patch.object(scan, "EXPECTED_COUNTS", self.expected)
        self.expected_patch.start()
        self.addCleanup(self.expected_patch.stop)

    def write(self, relative, rows, jsonl=True):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if jsonl:
            content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        else:
            content = json.dumps(rows, ensure_ascii=False)
        path.write_text(content, encoding="utf-8")

    def create_fixture(self):
        base, raw, packs = [], [], []
        for kind, scenes, per_scene in (("base", 20, 18), ("pack", 20, 10)):
            for s in range(scenes):
                for i in range(per_scene):
                    row = card(uid=f"{kind}-{s:02}-{i:02}", kind=kind, scene=f"{kind}_{s}")
                    if i < per_scene - 4:
                        row.update(zh="不要帮他送书。", en="Please avoid sending him books.")
                    if i == 0:
                        row.update(zh="我很累，他走了。", en="I was tired, he left early.")
                    # 源记录不预置扫描生成字段，检验完整原记录保留。
                    row.pop("source")
                    row.pop("source_kind")
                    (base if kind == "base" else packs).append(row)
                    if kind == "base":
                        raw.append(dict(row))
        base_reviewed = card(uid="base-reviewed", zh="你去吗？", en="Are you going?", scene="base_0")
        pack_reviewed = card(uid="pack-reviewed", kind="pack", scene="pack_0")
        new = card(uid=scan.NEW_UID, scene="courier", zh="能优先给我送吗？晚点家里就没人了。",
                   en="Can you deliver mine first? No one will be home later.")
        base.append(base_reviewed)
        raw.extend([base_reviewed, {**new, "en": "Can you deliver it to me first since no one's home?"}])
        packs.append(pack_reviewed)
        late = {**card(uid="phase-seven", kind="pack"), "phase": 7}
        self.write("data/sentences_polished/base.jsonl", base)
        self.write("data/sentences_polished/courier.jsonl", [new])
        self.write("data/sentences/base.jsonl", raw[:-1])
        self.write("data/sentences/courier.jsonl", [raw[-1]])
        self.write("data/packs/final/early.jsonl", packs)
        self.write("data/packs/final/late.jsonl", [late])
        patch = {"uid": base[1]["uid"], "zh": base[1]["zh"], "old_en": base[1]["en"],
                 "new_en": "Please don't help him send books.", "changed": True}
        self.write("data/patches/base.jsonl", [patch])
        self.old_patch = {"uid": scan.OLD_UID, "zh": "家里没人，能优先给我送吗？",
                          "old_en": "Can you deliver it to me first since no one's home?",
                          "new_en": "Can you deliver it first since no one's home?", "changed": True}
        self.write("data/patches/courier.jsonl", [self.old_patch])
        self.write(scan.HISTORY[0], [{"uid": scan.OLD_UID}, base_reviewed])
        self.write(scan.HISTORY[1], [pack_reviewed])
        self.approval = {"authorization": {"user_choice": "本地合入全部 7 条（推荐）"}, "items": [{
            "uid": scan.OLD_UID, "new_uid": scan.NEW_UID,
            "file": "data/sentences_polished/courier.jsonl", "raw_file": "data/sentences/courier.jsonl",
            "old_zh": self.old_patch["zh"], "zh": new["zh"], "old_en": self.old_patch["new_en"],
            "new_en": new["en"], "kind": "chinese_rewrite_new_uid",
        }]}
        self.write(scan.APPROVAL, self.approval, jsonl=False)
        self.write("data/sentence_overrides.json", {scan.NEW_UID: new["en"]}, jsonl=False)
        self.write("data/packs/overrides.json", {}, jsonl=False)

    def hashes(self):
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (self.root / "data").rglob("*") if p.is_file()}

    def load_jsonl(self, relative):
        return [json.loads(line) for line in (self.root / relative).read_text(encoding="utf-8").splitlines()]

    def test_cli_only_fixture_no_network_readonly_and_exact_outputs(self):
        before = self.hashes()
        with mock.patch.object(socket, "socket", side_effect=AssertionError("不得访问网络")), \
                mock.patch("builtins.print"):
            self.assertEqual(scan.main([]), 0)
        directory = self.root / scan.DEFAULT_OUT
        self.assertEqual(set(p.name for p in directory.iterdir()), {"scan.jsonl", "candidate_pool.jsonl", "proposed_sample.jsonl", "summary.json"})
        rows = self.load_jsonl(f"{scan.DEFAULT_OUT}/scan.jsonl")
        candidates = self.load_jsonl(f"{scan.DEFAULT_OUT}/candidate_pool.jsonl")
        sample = self.load_jsonl(f"{scan.DEFAULT_OUT}/proposed_sample.jsonl")
        summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 563)
        self.assertEqual(len(sample), 250)
        self.assertEqual(len({r["uid"] for r in sample}), 250)
        self.assertFalse(any(row["phase"] > 6 for row in rows + sample))
        self.assertTrue(all(not row["previously_reviewed"] and row["signals"] for row in candidates))
        self.assertEqual({r["uid"] for r in candidates}, {r["uid"] for r in rows if r["signals"] and not r["previously_reviewed"]})
        self.assertFalse({scan.OLD_UID, scan.NEW_UID, "base-reviewed", "pack-reviewed"}.intersection(row["uid"] for row in sample))
        new = next(row for row in rows if row["uid"] == scan.NEW_UID)
        self.assertTrue(new["previously_reviewed"])
        self.assertIn("manual_override", new["signals"])
        self.assertFalse(summary["selected"])
        self.assertTrue(summary["requires_user_confirmation"])
        self.assertTrue(summary["no_model_calls"])
        self.assertTrue(summary["no_anki_access"])
        self.assertEqual(summary["model_calls"], 0)
        self.assertIn("不是", summary["interpretation"])
        self.assertEqual(summary["source_sha256"], before)
        self.assertEqual(self.hashes(), before)
        for record in sample:
            source = {r["uid"]: r for r in self.load_jsonl(record["source"])}[record["uid"]]
            for key, value in source.items():
                if key not in {"source", "source_kind"}:
                    self.assertEqual(record[key], value)
        with mock.patch("builtins.print"):
            scan.main(["--out-dir", "reports/second"])
        self.assertEqual((directory / "proposed_sample.jsonl").read_bytes(), (self.root / "reports/second/proposed_sample.jsonl").read_bytes())
        outputs_before = {p.name: p.read_bytes() for p in directory.iterdir()}
        with self.assertRaises(SystemExit) as caught:
            scan.main([])
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(outputs_before, {p.name: p.read_bytes() for p in directory.iterdir()})
        self.assertEqual(self.hashes(), before)
        self.assertFalse(list((self.root / "reports").glob(".review_scan_*")))

    def test_paths_escape_existing_and_symlinks_rejected(self):
        for value in ("../reports/escape", "reports/../reports/escape", "/private/tmp/escape", "reports", "data/escape", "reports/nested/new"):
            with self.subTest(value=value), self.assertRaises(scan.ScanError):
                scan.output_path(value)
        allowed = self.root / "reports/new"
        self.assertEqual(scan.output_path(str(allowed)), allowed)
        allowed.mkdir()
        with self.assertRaises(scan.ScanError):
            scan.output_path(str(allowed))
        (self.root / "reports/link").symlink_to(self.root / "data", target_is_directory=True)
        with self.assertRaises(scan.ScanError):
            scan.output_path("reports/link")
        dangling = self.root / "reports/dangling"
        dangling.symlink_to(self.root / "not-present")
        with self.assertRaises(scan.ScanError):
            scan.output_path(str(dangling))
        reports = self.root / "reports"
        reports.rename(self.root / "reports-real")
        reports.symlink_to(self.root / "reports-real", target_is_directory=True)
        with self.assertRaises(scan.ScanError):
            scan.output_path("reports/new")

    def test_patch_tampering_missing_history_and_input_symlinks_fail_closed(self):
        self.write("data/patches/base.jsonl", [{"uid": "base-00-01", "zh": "不要帮他送书。", "old_en": "Wrong original.", "new_en": "New text."}])
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()
        self.create_fixture()
        (self.root / scan.HISTORY[1]).unlink()
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()
        self.create_fixture()
        path = self.root / "data/sentences/base.jsonl"
        path.rename(self.root / "raw-real.jsonl")
        path.symlink_to(self.root / "raw-real.jsonl")
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()

    def test_missing_or_changed_rekey_evidence_fails(self):
        changed = copy.deepcopy(self.approval)
        changed["items"][0]["new_uid"] = "unapproved-new-uid"
        self.write(scan.APPROVAL, changed, jsonl=False)
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()
        self.write(scan.APPROVAL, self.approval, jsonl=False)
        current = self.load_jsonl("data/sentences_polished/courier.jsonl")
        current[0]["en"] = "Unapproved change."
        self.write("data/sentences_polished/courier.jsonl", current)
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()

    def test_rekey_preserves_generated_english_separately_from_formal(self):
        full, raw, _, _, _, _, _ = scan.load_corpus()
        formal = next(row for row in full if row["uid"] == scan.NEW_UID)
        self.assertNotEqual(raw[scan.NEW_UID]["en"], formal["en"])
        self.assertEqual(raw[scan.NEW_UID]["en"], self.old_patch["old_en"])
        self.write("data/sentences/courier.jsonl", [{**raw[scan.NEW_UID], "en": formal["en"]}])
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()

    def test_duplicate_history_and_formal_uid_fail(self):
        self.write(scan.HISTORY[1], [{"uid": scan.OLD_UID}])
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()
        self.create_fixture()
        self.write("data/packs/final/duplicate.jsonl", [self.load_jsonl("data/packs/final/early.jsonl")[0]])
        with self.assertRaises(scan.ScanError):
            scan.load_corpus()

    def test_publish_is_atomic_no_replace_even_concurrent_empty_directory(self):
        destination = self.root / "reports/concurrent"
        staging = self.root / "reports/staging"
        staging.mkdir()
        (staging / "content.json").write_text("{}", encoding="utf-8")
        destination.mkdir()
        with self.assertRaises(scan.ScanError):
            scan.rename_new_directory(staging, destination)
        self.assertTrue((staging / "content.json").exists())
        self.assertEqual(list(destination.iterdir()), [])
        destination.rmdir()
        scan.rename_new_directory(staging, destination)
        self.assertFalse(staging.exists())
        self.assertTrue((destination / "content.json").exists())

    def test_publish_failure_cleans_staging_and_never_changes_inputs(self):
        before = self.hashes()
        with mock.patch.object(scan, "rename_new_directory", side_effect=OSError("模拟原子发布失败")):
            with self.assertRaises(SystemExit):
                scan.main(["--out-dir", "reports/failure"])
        self.assertFalse((self.root / "reports/failure").exists())
        self.assertFalse(list((self.root / "reports").glob(".review_scan_*")))
        self.assertEqual(self.hashes(), before)

    def test_changed_input_aborts_before_publish(self):
        full, raw, patches, excluded, history, overrides, inputs = scan.load_corpus()
        rows = scan.scan_rows(full, raw, patches, excluded, overrides)
        # 内存 fixture 将全部可抽条目标为强线索，验证截取后的未覆盖计数。
        for row in rows:
            if not row["previously_reviewed"] and "comma_clause_candidate" not in row["signals"]:
                row["signals"].append("comma_clause_candidate")
        sample, allocation = scan.propose_sample(rows)
        candidates = [row for row in rows if row["signals"] and not row["previously_reviewed"]]
        summary = scan.build_summary(rows, candidates, sample, allocation, history, inputs)
        self.assertEqual(summary["sampling"]["strong_uncovered"]["count"], 560 - 250)
        destination = scan.output_path("reports/changed")
        (self.root / scan.HISTORY[0]).write_text("{}\n", encoding="utf-8")
        with self.assertRaises(scan.ScanError):
            scan.write_reports(destination, rows, candidates, sample, summary, inputs)
        self.assertFalse(destination.exists())
        self.assertFalse(list((self.root / "reports").glob(".review_scan_*")))

    def test_count_drift_and_invalid_size_create_no_report(self):
        with mock.patch.object(scan, "EXPECTED_COUNTS", {**self.expected, "all": 5692}):
            with self.assertRaises(SystemExit):
                scan.main(["--out-dir", "reports/drift"])
        for size in ("199", "301"):
            with self.assertRaises(SystemExit):
                scan.main(["--sample-size", size, "--out-dir", "reports/invalid"])
        self.assertEqual(list((self.root / "reports").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
