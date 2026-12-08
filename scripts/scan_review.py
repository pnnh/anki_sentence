#!/usr/bin/env python3
"""只读、无模型的早期正式库扫描；样本只是待确认建议，不执行审校。"""

import argparse
import ctypes
import errno
import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

from pack_patterns import LABELS, MAX_WORDS

ROOT = Path(__file__).resolve().parent.parent
SEED = 20261208
DEFAULT_OUT = "reports/review_35b_scan_20261208_01"
HISTORY = (
    "data/review_35b/pilot_20261120/input.jsonl",
    "data/review_35b/focused_20261120_01/input.jsonl",
)
APPROVAL = "data/review_35b/merge_20261120_02/approval.json"
OLD_UID = "courier-91fe2e1627"
NEW_UID = "courier-b2f830678a"
EXPECTED_COUNTS = {
    "all": 5692, "eligible": 5442, "eligible_base": 3522,
    "eligible_pack": 1920, "history": 250,
}
SCENE_CAPS = {"base": 12, "pack": 5}
STRONG = {"question_function_mismatch", "comma_clause_candidate"}
RULE_NOTES = {
    "question_function_mismatch": "中文有问号而英文无问号；仅是交际功能复核线索，非错误判定。",
    "comma_clause_candidate": "窄筛逗号两侧可能有独立主谓；不做全语法解析，也不判定逗号拼接错误。",
    "wh_or_confirmation": "疑问词或确认疑问仅用于排序，不要求中英文逐字对应。",
    "negation_or_condition": "表层否定/条件标记仅供复核；差异不是缺失错误，avoid/fewer/refuse/before 等可表达相关含义。",
    "speaker_or_object": "角色或对象方向词仅供复核，不根据词面判定借还、主客体或说话者错误。",
    "number_or_time": "数字或时间表达仅用于排序，不根据词面差异判错。",
    "actual_reverted": "当前基础英文等于经校验的 raw 且 patch 曾改写，或扩展保留回退标记；回退不等于翻译错误。",
    "historical_reverted": "历史回退线索；人工覆盖后不声称当前润色失败或英文错误。",
    "manual_override": "人工覆盖是编辑来源信息，不是正确性或错误性的证明。",
}
ZH_WH = re.compile(r"为什么|为何|哪|怎么|怎样|多久|多少|几时|几点|几天|谁|什么|是否")
ZH_CONFIRM = re.compile(r"[吗吧](?=[？?。.!！]|\s*$)")
ZH_NEG = re.compile(r"不|没|无|别|除非|否则|如果|要是")
EN_NEG = re.compile(r"\b(?:not|no|never|unless|if|without)\b|\b[a-z]+n't\b", re.I)
ZH_ROLES = re.compile(r"借|还|带|拿|告诉|说|帮|送")
EN_ROLES = re.compile(r"\b(?:i|me|you|he|him|she|her|we|us|they|them|borrow|lend|return|bring|take|tell|say|help|send)\b", re.I)
ZH_TIME = re.compile(r"\d+(?:[:：.]\d+)?|[一二两三四五六七八九十百千万]+|今天|明天|昨天|现在|稍后|晚点|早上|晚上|分钟|小时|星期|周末|几点|多久|多少")
EN_TIME = re.compile(r"\b\d+(?:[:.]\d+)?\b|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|today|tomorrow|yesterday|now|later|morning|evening|night|minutes?|hours?|days?|weeks?|months?|years?)\b", re.I)
SUBORDINATE = re.compile(r"^(?:if|unless|after|before|when|while|because|although|though|since|once|until|as|even|provided|assuming|whether|who|which|where)\b", re.I)
COORDINATE = re.compile(r"\b(?:and|or|but|so|yet|for|nor|then)\b", re.I)
SUBJECT = r"(?:i|you|he|she|it|we|they|this|that|(?:the|my|your|his|her|our|their)\s+(?:package|bus|train|room|door|car|camera|phone|friend|teacher|doctor|driver|order|food|key|keys))"
PREDICATE = r"(?:am|is|are|was|were|have|has|had|do|does|did|can|could|will|would|should|must|might|may|need|needs|want|wants|think|thinks|know|knows|ask|asked|say|says|said|tell|tells|told|left|went|came|arrived|look|looks|work|works|costs|stopped|missed|forgot|feel|feels|felt|lost|got|help|helps|helped)"
INDEPENDENT = re.compile(
    rf"^{SUBJECT}(?:'(?:m|re|s|ve|d|ll)\b|\s+(?:(?:not|never|just|already|still|really)\s+){{0,2}}{PREDICATE}\b)", re.I)


class ScanError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ScanError(message)


def normalize(text):
    return unicodedata.normalize("NFKC", text).translate(str.maketrans({
        "’": "'", "‘": "'", "ʼ": "'", "＇": "'",
    }))


def comma_evidence(en):
    """故意只检查一个逗号、显式主语与有限谓语；漏报好于泛化误报。"""
    text = normalize(en).strip()
    if text.count(",") != 1:
        return None
    left, right = (part.strip() for part in text.split(","))
    if not left or not right or re.search(r"[.;?!]", left):
        return None
    if SUBORDINATE.match(left) or SUBORDINATE.match(right):
        return None
    if COORDINATE.search(left) or COORDINATE.search(right):
        return None
    if INDEPENDENT.match(left) and INDEPENDENT.match(right):
        return {"left_clause": left, "right_clause": right, "method": "有限词表主谓窄筛"}
    return None


class Inputs:
    """解析和 SHA 使用同一次只读快照，发布前再次核验内容未变。"""

    def __init__(self):
        self.root = ROOT.resolve()
        self.source_sha256 = {}

    def path(self, relative):
        path = self.root / relative
        require(path.is_relative_to(self.root) and ".." not in path.parts, f"输入路径越界：{relative}")
        require(not any(p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(self.root)),
                f"输入不可为符号链接：{relative}")
        require(path.is_file(), f"缺少输入：{relative}")
        return path

    def read(self, relative, jsonl=True):
        data = self.path(relative).read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        require(relative not in self.source_sha256 or self.source_sha256[relative] == checksum,
                f"扫描期间输入发生变化：{relative}")
        self.source_sha256[relative] = checksum
        try:
            text = data.decode("utf-8")
            if not jsonl:
                return json.loads(text)
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            require(all(isinstance(row, dict) for row in rows), f"JSONL 必须是对象：{relative}")
            return rows
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ScanError(f"输入格式无效：{relative}：{exc}") from exc

    def files(self, directory):
        parent = self.root / directory
        require(parent.is_dir() and not parent.is_symlink(), f"缺少或不安全的输入目录：{directory}")
        require(not any(p.is_symlink() for p in parent.parents if p.is_relative_to(self.root)),
                f"输入目录不可经过符号链接：{directory}")
        paths = sorted(parent.glob("*.jsonl"))
        require(bool(paths), f"输入目录为空：{directory}")
        return [p.relative_to(self.root).as_posix() for p in paths]

    def verify(self):
        for relative, checksum in self.source_sha256.items():
            require(hashlib.sha256(self.path(relative).read_bytes()).hexdigest() == checksum,
                    f"扫描期间输入发生变化：{relative}")


def uid_index(rows, label):
    result = {}
    for row in rows:
        uid = row.get("uid")
        require(isinstance(uid, str) and bool(uid.strip()), f"{label} 缺少 UID")
        require(uid not in result, f"{label} UID 重复：{uid}")
        result[uid] = row
    return result


def validate_card(row, label):
    for key in ("uid", "zh", "en", "scene", "scene_zh", "micro_zh"):
        require(isinstance(row.get(key), str) and bool(row[key].strip()), f"{label} 字段无效：{key}")
    require(type(row.get("phase")) is int and row["phase"] >= 1, f"{label} phase 无效")


def override_english(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("en")
    return None


def load_corpus():
    inputs = Inputs()
    full = []
    for kind, directory in (("base", "data/sentences_polished"), ("pack", "data/packs/final")):
        for relative in inputs.files(directory):
            for row in inputs.read(relative):
                validate_card(row, relative)
                require(kind != "base" or row["phase"] <= 6, "基础正式库出现 phase>6，请重新确认范围")
                if kind == "pack" and row["phase"] > 6:
                    continue
                require(kind != "pack" or isinstance(row.get("pack"), str), f"扩展缺少 pack：{row['uid']}")
                full.append({**row, "source": relative, "source_kind": kind})
    current = uid_index(full, "早期正式库")
    raw_rows, patch_rows = [], []
    for relative in inputs.files("data/sentences"):
        raw_rows.extend(inputs.read(relative))
    for relative in inputs.files("data/patches"):
        patch_rows.extend(inputs.read(relative))
    raw, patches = uid_index(raw_rows, "raw"), uid_index(patch_rows, "patch")
    history_rows = []
    for relative in HISTORY:
        rows = inputs.read(relative)
        uid_index(rows, relative)
        history_rows.extend(rows)
    history = set(uid_index(history_rows, "两次历史 input"))

    approval = inputs.read(APPROVAL, jsonl=False)
    require(isinstance(approval, dict) and isinstance(approval.get("items"), list), "rekey 批准证据格式无效")
    authorization = approval.get("authorization")
    require(isinstance(authorization, dict) and authorization.get("user_choice") == "本地合入全部 7 条（推荐）",
            "rekey 缺少既有用户批准证据")
    rekeys = [item for item in approval["items"] if isinstance(item, dict)
              and item.get("uid") == OLD_UID and item.get("new_uid") == NEW_UID]
    require(len(rekeys) == 1, "rekey 批准证据缺失或重复")
    rekey = rekeys[0]
    require(rekey.get("kind") == "chinese_rewrite_new_uid"
            and rekey.get("file") == "data/sentences_polished/courier.jsonl"
            and rekey.get("raw_file") == "data/sentences/courier.jsonl", "rekey 证据身份不匹配")
    require(OLD_UID in history and OLD_UID not in current and OLD_UID not in raw,
            "旧 UID 历史/正式库状态不符")
    require(NEW_UID in current and NEW_UID in raw, "新 UID 未同时出现在正式库和 raw")
    for rec in (current[NEW_UID], raw[NEW_UID]):
        require(rec.get("zh") == rekey.get("zh"), "rekey 中文与批准证据不符")
    require(current[NEW_UID].get("en") == rekey.get("new_en"), "rekey 正式英文与批准证据不符")
    old_patch = patches.get(OLD_UID)
    require(old_patch is not None and raw[NEW_UID].get("en") == old_patch.get("old_en"),
            "rekey 原始生成英文发生未批准变化")
    require(current[NEW_UID]["source"] == rekey["file"], "rekey 正式来源不符")
    require(not (history - {OLD_UID} - set(current)), "历史 UID 在当前早期库缺失且无批准的 rekey")
    excluded = history | {OLD_UID, NEW_UID}

    for uid, patch in patches.items():
        require(all(isinstance(patch.get(k), str) and bool(patch[k].strip()) for k in ("old_en", "new_en", "zh")),
                f"patch 缺少原文/改文：{uid}")
        if "changed" in patch:
            require(type(patch["changed"]) is bool and patch["changed"] == (patch["old_en"] != patch["new_en"]),
                    f"patch changed 与 old/new 不符：{uid}")
        if uid == OLD_UID:
            require(patch["zh"] == rekey.get("old_zh") and patch["new_en"] == rekey.get("old_en"),
                    "旧 UID patch 与 rekey 批准证据不符")
        else:
            require(uid in raw and patch["old_en"] == raw[uid].get("en")
                    and patch["zh"] == raw[uid].get("zh"), f"patch old_en/中文与 raw 不一致：{uid}")
    for row in full:
        if row["source_kind"] == "base":
            require(row["uid"] in raw and row["zh"] == raw[row["uid"]].get("zh"),
                    f"基础 UID/中文与 raw 不符：{row['uid']}")

    overrides = {}
    for kind, relative in (("base", "data/sentence_overrides.json"), ("pack", "data/packs/overrides.json")):
        value = inputs.read(relative, jsonl=False)
        require(isinstance(value, dict), f"override 格式无效：{relative}")
        overrides[kind] = value
    return full, raw, patches, excluded, history, overrides, inputs


def detect_signals(row, raw=None, patch=None, override=None):
    for flag in ("manual_override", "polish_reverted", "prior_polish_reverted"):
        require(flag not in row or type(row[flag]) is bool, f"回退/覆盖标记必须为布尔值：{row['uid']} / {flag}")
    zh, en = normalize(row["zh"]), normalize(row["en"])
    evidence = {}

    def add(name, details):
        evidence[name] = {"note": RULE_NOTES[name], **details}

    if "?" in zh and "?" not in en:
        add("question_function_mismatch", {"zh_has_question_mark": True, "en_has_question_mark": False})
    comma = comma_evidence(en)
    if comma:
        add("comma_clause_candidate", comma)
    wh, confirmation = ZH_WH.findall(zh), ZH_CONFIRM.findall(zh)
    if wh or confirmation:
        add("wh_or_confirmation", {"zh_wh_tokens": wh, "zh_confirmation_tokens": confirmation})
    zh_neg, en_neg = ZH_NEG.findall(zh), EN_NEG.findall(en)
    if zh_neg or en_neg:
        add("negation_or_condition", {"zh_tokens": zh_neg, "en_tokens": en_neg,
            "surface_marker_presence_differs": bool(zh_neg) != bool(en_neg), "semantic_mismatch_asserted": False})
    roles = ZH_ROLES.findall(zh)
    if roles:
        add("speaker_or_object", {"zh_tokens": roles, "en_tokens": EN_ROLES.findall(en)})
    zh_time, en_time = ZH_TIME.findall(zh), EN_TIME.findall(en)
    if zh_time or en_time:
        add("number_or_time", {"zh_tokens": zh_time, "en_tokens": en_time})

    manual = bool(row.get("manual_override")) or override is not None
    if override is not None:
        require(override_english(override) == row["en"], f"当前英文与人工 override 不一致：{row['uid']}")
    if manual:
        add("manual_override", {"record_flag": bool(row.get("manual_override")), "override_file_match": override is not None})
    if row["source_kind"] == "base" and patch is not None:
        require(raw is not None and patch.get("uid") == row["uid"] == raw.get("uid")
                and patch.get("old_en") == raw.get("en") and patch.get("zh") == raw.get("zh"),
                f"基础回退证据与 raw 不符：{row['uid']}")
        changed = patch["new_en"] != patch["old_en"]
        equals_raw = row["en"] == raw["en"]
        flagged_history = bool(row.get("polish_reverted") or row.get("prior_polish_reverted"))
        if changed and (equals_raw or flagged_history):
            # 未覆盖的基础实际回退只依赖 UID + raw + patch + 当前文本，不依赖标记。
            name = "actual_reverted" if equals_raw and not manual else "historical_reverted"
            add(name, {"raw_en": raw["en"], "patch_old_en": patch["old_en"],
                "patch_new_en": patch["new_en"], "current_equals_raw": equals_raw,
                "manual_override": manual, "historical_flag": flagged_history, "patch_raw_validated": True})
    elif row["source_kind"] == "pack" and (row.get("polish_reverted") or row.get("prior_polish_reverted")):
        add("historical_reverted" if manual else "actual_reverted", {
            "basis": "扩展回退元数据，未据此断言当前翻译错误",
            "polish_reverted": bool(row.get("polish_reverted")),
            "prior_polish_reverted": bool(row.get("prior_polish_reverted")), "manual_override": manual,
        })
    signals = [name for name in RULE_NOTES if name in evidence]
    return signals, {name: evidence[name] for name in signals}


def scan_rows(full, raw, patches, excluded, overrides):
    rows = []
    for original in sorted(full, key=lambda row: (row["source"], row["uid"])):
        row = dict(original)
        uid, kind = row["uid"], row["source_kind"]
        signals, evidence = detect_signals(row, raw.get(uid), patches.get(uid), overrides[kind].get(uid))
        reviewed = uid in excluded
        tier = "strong" if STRONG.intersection(signals) else "compound" if len(signals) >= 2 else "signal" if signals else "no_signal"
        row.update(signals=signals, signal_evidence=evidence, previously_reviewed=reviewed,
                   selection_stratum="previously_reviewed" if reviewed else f"{kind}_{tier}",
                   exclusion_reason="historical_input_or_approved_rekey" if reviewed else None)
        rows.append(row)
    return rows


def quotas(sample_size):
    require(type(sample_size) is int and 200 <= sample_size <= 300, "sample-size 必须在 200–300 之间")
    base = round(sample_size * 0.64)
    result = {}
    for kind, count in (("base", base), ("pack", sample_size - base)):
        random_count = round(count * 0.20)
        result[kind] = {"total": count, "risk": count - random_count, "random": random_count, "scene_cap": SCENE_CAPS[kind]}
    return result


def risk_score(row):
    signals = set(row["signals"])
    score = sum({"question_function_mismatch": 40, "comma_clause_candidate": 30,
                 "actual_reverted": 20, "historical_reverted": 8, "negation_or_condition": 7,
                 "speaker_or_object": 7, "wh_or_confirmation": 4, "number_or_time": 3,
                 "manual_override": 1}.get(name, 0) for name in signals)
    if {"negation_or_condition", "speaker_or_object"} <= signals:
        score += 20
        if {"actual_reverted", "historical_reverted"}.intersection(signals):
            score += 20
    return score + 3 * max(0, len(signals) - 1)


def capacity(rows, cap):
    return sum(min(count, cap) for count in Counter(row["scene"] for row in rows).values())


def propose_sample(rows, sample_size=250):
    allocation, rng, proposed = quotas(sample_size), random.Random(SEED), []
    require(len(rows) == len({row["uid"] for row in rows}), "抽样输入 UID 重复")
    for kind, quota in allocation.items():
        eligible = sorted((row for row in rows if row["source_kind"] == kind and not row["previously_reviewed"]), key=lambda row: row["uid"])
        require(all(row["phase"] <= 6 and row["uid"] not in {OLD_UID, NEW_UID} for row in eligible), "抽样池含禁入条目")
        risk = [row for row in eligible if row["signals"]]
        cap = quota["scene_cap"]
        require(capacity(eligible, cap) >= quota["total"], f"{kind} 场景上限下总配额不可行")
        require(capacity(risk, cap) >= quota["risk"], f"{kind} 风险池在场景上限下配额不可行")
        tie = {row["uid"]: rng.random() for row in eligible}
        ranked = sorted(risk, key=lambda row: (-bool(STRONG.intersection(row["signals"])), -risk_score(row), tie[row["uid"]], row["uid"]))
        used, scene_counts = set(), Counter()

        def add(row, method):
            used.add(row["uid"])
            scene_counts[row["scene"]] += 1
            pattern = row.get("pattern")
            target = LABELS.get(pattern) if kind == "pack" else "忠实表达日常交际含义；无必需语法或词组目标。"
            require(isinstance(target, str) and bool(target), f"未定义学习目标：{row['uid']} / {pattern}")
            proposed.append({**row, "max_words": MAX_WORDS.get(row.get("pack"), 16),
                             "learning_target": target, "sample_kind": f"{kind}_{method}",
                             "risk_reasons": list(row["signals"]), "risk_score": risk_score(row)})

        for row in ranked:
            if len(used) == quota["risk"]:
                break
            if scene_counts[row["scene"]] < cap:
                add(row, "risk")
        require(len(used) == quota["risk"], f"{kind} 风险配额不足；不静默修改配额")
        # 从剩余全部可抽条目随机排列，保留命中信号；对照绝非只从风险池抽取。
        remaining = [row for row in eligible if row["uid"] not in used]
        for row in rng.sample(remaining, len(remaining)):
            if len(used) == quota["total"]:
                break
            if scene_counts[row["scene"]] < cap:
                add(row, "random")
        require(len(used) == quota["total"], f"{kind} 随机对照配额不足；不静默修改配额")
    require(len(proposed) == sample_size == len({row["uid"] for row in proposed}), "样本数量或 UID 唯一性失败")
    for audit_id, row in enumerate(proposed, 1):
        row["audit_id"] = audit_id
    return proposed, allocation


def distribution(rows):
    def counts(values):
        return dict(sorted(Counter(values).items()))
    return {
        "count": len(rows), "base_pack": counts(row["source_kind"] for row in rows),
        "pack_family": counts(row.get("pack", "base") for row in rows),
        "phase": counts(str(row["phase"]) for row in rows),
        "scene": counts(row["scene"] for row in rows),
        "signals": counts(signal for row in rows for signal in row["signals"]),
        "selection_stratum": counts(row["selection_stratum"] for row in rows),
        "sample_kind": counts(row["sample_kind"] for row in rows if "sample_kind" in row),
    }


def build_summary(rows, candidates, sample, allocation, history, inputs):
    eligible = [row for row in rows if not row["previously_reviewed"]]
    selected_ids = {row["uid"] for row in sample}
    counts = {"all": len(rows), "eligible": len(eligible), "candidates": len(candidates),
              "sample": len(sample), "previously_reviewed": len(rows) - len(eligible),
              "history": len(history), "eligible_base": sum(row["source_kind"] == "base" for row in eligible),
              "eligible_pack": sum(row["source_kind"] == "pack" for row in eligible)}
    for key, expected in EXPECTED_COUNTS.items():
        require(counts[key] == expected, f"范围基线不符：{key}={counts[key]}，预期 {expected}；需人工确认后再调整")
    strong = [row for row in eligible if STRONG.intersection(row["signals"])]
    return {
        "selected": False, "sample_proposed": True, "requires_user_confirmation": True,
        "no_model_calls": True, "model_calls": 0, "no_anki_access": True, "formal_inputs_read_only": True,
        "seed": SEED, "sample_size": len(sample), "counts": counts,
        "scope": "全部基础 sentences_polished + 扩展 packs/final phase<=6；排除旧250条及其批准的新 UID 改写。",
        "interpretation": "每条规则命中仅为复核线索，不是真实错误率。样本未获下一批审校确认，未调用模型或访问 Anki。",
        "rule_notes": RULE_NOTES,
        "sampling": {"quotas": allocation,
            "quota_rounding": "基础按64%四舍五入，扩展取剩余；每类随机对照按20%四舍五入，默认160/90及32/18。",
            "risk_order": "窄规则强线索优先，再按角色/否定/回退交集及组合分数排序；固定种子打破同分。",
            "random_control": "random.sample 剩余全部可抽条目后按场景上限取对照，保留信号；并非仅从风险池抽，也非无约束均匀样本。",
            "strong_signals": sorted(STRONG),
            "strong_eligible": distribution(strong),
            "strong_uncovered": distribution([row for row in strong if row["uid"] not in selected_ids])},
        "distributions": {"all": distribution(rows), "eligible": distribution(eligible),
                          "candidates": distribution(candidates), "sample": distribution(sample)},
        "source_sha256": dict(sorted(inputs.source_sha256.items())),
        "implementation_sha256": {f"scripts/{path.name}": hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in (Path(__file__).resolve(), Path(__file__).resolve().with_name("pack_patterns.py"))},
        "outputs": ["scan.jsonl", "candidate_pool.jsonl", "proposed_sample.jsonl", "summary.json"],
    }


def output_path(value):
    root = ROOT.resolve()
    reports = root / "reports"
    require(reports.is_dir() and not reports.is_symlink(), "reports 必须是项目内既有真实目录")
    supplied = Path(value)
    require(".." not in supplied.parts, "out-dir 不允许路径逃逸或 ..")
    path = supplied if supplied.is_absolute() else root / supplied
    require(path.parent == reports and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", path.name),
            "out-dir 仅允许项目 reports 的直接新子目录")
    require(not os.path.lexists(path), "报告目录已存在，禁止覆盖")
    require(path.resolve().parent == reports, "out-dir 路径逃逸")
    return path


def rename_new_directory(staging, destination):
    """系统原子 NOREPLACE 重命名；普通 rename 会覆盖并发创建的空目录。"""
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename = library.renameatx_np
        flag = 0x00000004  # RENAME_EXCL
        cwd_fd = -2  # AT_FDCWD on macOS
    elif sys.platform.startswith("linux") and hasattr(library, "renameat2"):
        rename = library.renameat2
        flag, cwd_fd = 1, -100  # RENAME_NOREPLACE, AT_FDCWD
    else:
        raise ScanError("本平台缺少原子禁止覆盖目录重命名支持；未生成报告")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(cwd_fd, os.fsencode(staging), cwd_fd, os.fsencode(destination), flag):
        error = ctypes.get_errno()
        if error in (errno.EEXIST, errno.ENOTEMPTY):
            raise ScanError("报告目录已存在或被并发创建，禁止覆盖")
        raise OSError(error, os.strerror(error), str(destination))


def write_reports(destination, rows, candidates, sample, summary, inputs):
    # 重新验证路径，确保数据处理期间出现的目标目录也不会被覆盖。
    require(output_path(str(destination)) == destination, "报告路径变化")
    staging = Path(tempfile.mkdtemp(prefix=".review_scan_", dir=destination.parent))
    try:
        for name, records in (("scan.jsonl", rows), ("candidate_pool.jsonl", candidates), ("proposed_sample.jsonl", sample)):
            with (staging / name).open("x", encoding="utf-8") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        with (staging / "summary.json").open("x", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        inputs.verify()
        require(not destination.parent.is_symlink() and destination.parent.resolve() == ROOT.resolve() / "reports",
                "报告父目录变化")
        rename_new_directory(staging, destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=DEFAULT_OUT, help="仅允许 reports 内全新的直接子目录")
    parser.add_argument("--sample-size", type=int, default=250, help="200–300，默认250；仅生成待确认样本")
    args = parser.parse_args(argv)
    try:
        quotas(args.sample_size)
        destination = output_path(args.out_dir)
        full, raw, patches, excluded, history, overrides, inputs = load_corpus()
        rows = scan_rows(full, raw, patches, excluded, overrides)
        candidates = [row for row in rows if not row["previously_reviewed"] and row["signals"]]
        sample, allocation = propose_sample(rows, args.sample_size)
        summary = build_summary(rows, candidates, sample, allocation, history, inputs)
        write_reports(destination, rows, candidates, sample, summary, inputs)
    except (ScanError, OSError) as exc:
        parser.exit(2, f"离线扫描失败：{exc}\n")
    print(f"已生成待确认扫描报告：{destination}；样本{len(sample)}条。规则命中不是错误率；无模型调用、无 Anki 访问。")
    return 0


if __name__ == "__main__":
    main()
