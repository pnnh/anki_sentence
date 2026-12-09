#!/usr/bin/env python3
"""NGSL 1.2 wordlist loading, English token normalization, and coverage counting."""

import csv
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

WORDLIST_DIR = Path(__file__).resolve().parent.parent / "data" / "wordlists" / "ngsl_12"
STATS_FILE = "NGSL_12_stats.csv"
LEMMA_FILE = "NGSL_12_lemmatized.csv"
SUPPLEMENTARY_FILE = "NGSL_12_supplementary.csv"

WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*(?:-[A-Za-z]+)*")
# 两轮对话把说话人写在英文行首，例如 "A: What time do you open?"。
SPEAKER_LABEL_RE = re.compile(r"^[ \t]*[A-Z][ \t]*:[ \t]*", re.M)

# 排除单字母 token 前必须保留冠词和代词，否则 "a"/"I" 会被误删。
SINGLE_LETTER_WORDS = frozenset({"a", "i"})

CONTRACTIONS = {
    "don't": "do",
    "doesn't": "does",
    "didn't": "did",
    "isn't": "is",
    "aren't": "are",
    "wasn't": "was",
    "weren't": "were",
    "haven't": "have",
    "hasn't": "has",
    "hadn't": "had",
    "can't": "can",
    "couldn't": "could",
    "won't": "will",
    "wouldn't": "would",
    "shouldn't": "should",
    "mustn't": "must",
    "needn't": "need",
    "mightn't": "might",
    "shan't": "shall",
}

CLITIC_SUFFIXES = ("'s", "'m", "'re", "'ll", "'ve", "'d")


def strip_speaker_labels(text):
    return SPEAKER_LABEL_RE.sub("", text)


def normalize_contraction(word):
    token = word.lower()
    if token in CONTRACTIONS:
        return CONTRACTIONS[token]
    for suffix in CLITIC_SUFFIXES:
        if token.endswith(suffix) and len(token) > len(suffix):
            return token[: -len(suffix)]
    return token.rstrip("'")


def iter_words(text):
    """Yield normalized lowercase tokens, skipping dialogue labels and A/B option marks.

    Hyphenated compounds stay one token so "check-in" is not split into two words;
    a compound counts as covered only when every part is covered.
    """
    for raw in WORD_RE.findall(strip_speaker_labels(text)):
        parts = [normalize_contraction(part) for part in raw.split("-")]
        parts = [
            part
            for part in parts
            if part and not (len(part) == 1 and part not in SINGLE_LETTER_WORDS)
        ]
        if parts:
            yield "-".join(parts)


@dataclass(frozen=True)
class WordList:
    lemmas: frozenset
    rank_by_lemma: dict
    lemma_by_form: dict

    def lemma(self, token):
        return self.lemma_by_form.get(token, token)

    def covered(self, token, top=None):
        if "-" in token:
            return all(self.covered(part, top) for part in token.split("-"))
        lemma = self.lemma(token)
        if lemma not in self.lemmas:
            return False
        if top is None:
            return True
        rank = self.rank_by_lemma.get(lemma)
        return rank is not None and rank <= top


def _read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.reader(handle):
            cells = [cell.strip() for cell in row if cell.strip()]
            if not cells or cells[0].startswith("##"):
                continue
            yield cells


def verify_checksums(directory=WORDLIST_DIR):
    directory = Path(directory)
    expected = json.loads((directory / "checksums.json").read_text(encoding="utf-8"))
    if not expected:
        raise ValueError(f"NGSL checksum manifest is empty: {directory / 'checksums.json'}")
    for name, digest in expected.items():
        path = directory / name
        if not path.is_file():
            raise FileNotFoundError(f"NGSL wordlist file missing: {path}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError(
                f"NGSL wordlist checksum mismatch: {path} "
                f"(expected {digest}, got {actual})"
            )


@lru_cache(maxsize=4)
def load_wordlist(directory=WORDLIST_DIR):
    directory = Path(directory)
    verify_checksums(directory)

    rank_by_lemma = {}
    with open(directory / STATS_FILE, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            rank_by_lemma[row["Lemma"].strip()] = int(row["SFI Rank"])

    lemmas = set(rank_by_lemma)
    candidates = {}
    for cells in _read_rows(directory / LEMMA_FILE):
        head = cells[0]
        if head not in rank_by_lemma:
            continue
        for form in cells:
            candidates.setdefault(form.lower(), set()).add(head)

    for cells in _read_rows(directory / SUPPLEMENTARY_FILE):
        head = cells[0]
        lemmas.add(head)
        for form in cells:
            candidates.setdefault(form.lower(), set()).add(head)

    unranked = len(rank_by_lemma) + 1
    lemma_by_form = {
        form: min(heads, key=lambda head: rank_by_lemma.get(head, unranked))
        for form, heads in candidates.items()
    }
    return WordList(frozenset(lemmas), rank_by_lemma, lemma_by_form)


def summarize(words, wordlist, include_missing=True):
    """Coverage of an iterable of normalized tokens against the full list and top-N cutoffs."""
    word_counts = Counter(words)
    lemma_of = {word: wordlist.lemma(word) for word in word_counts}
    lemma_counts = Counter()
    for word, count in word_counts.items():
        lemma_counts[lemma_of[word]] += count

    total = {
        "tokens": sum(word_counts.values()),
        "token_types": len(word_counts),
        "lemma_types": len(lemma_counts),
    }

    def ratio(part, whole):
        return round(part / whole, 4) if whole else 0.0

    result = {"total": total}
    for label, top in (("all", None), ("top_1000", 1000), ("top_2000", 2000)):
        covered_words = [word for word in word_counts if wordlist.covered(word, top)]
        covered_lemmas = {lemma_of[word] for word in covered_words}
        tokens = sum(word_counts[word] for word in covered_words)
        result[label] = {
            "tokens": tokens,
            "token_types": len(covered_words),
            "lemma_types": len(covered_lemmas),
            "token_ratio": ratio(tokens, total["tokens"]),
            "token_type_ratio": ratio(len(covered_words), total["token_types"]),
            "lemma_type_ratio": ratio(len(covered_lemmas), total["lemma_types"]),
        }

    if include_missing:
        result["missing"] = [
            [word, count]
            for word, count in word_counts.most_common()
            if not wordlist.covered(word)
        ]
    return result
