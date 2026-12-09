import shutil
import tempfile
import unittest
from pathlib import Path

import ngsl


class WordListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words = ngsl.load_wordlist()

    def test_vendored_files_match_checksums(self):
        ngsl.verify_checksums()
        self.assertEqual(len(self.words.rank_by_lemma), 2809)
        self.assertEqual(len(self.words.lemmas), 2861)

    def test_rank_cutoffs(self):
        self.assertTrue(self.words.covered("the", 1000))
        self.assertFalse(self.words.covered("thirst", 1000))
        self.assertFalse(self.words.covered("thirst", 2000))
        self.assertTrue(self.words.covered("thirst"))

    def test_unranked_supplementary_words_are_full_list_only(self):
        self.assertTrue(self.words.covered("monday"))
        self.assertFalse(self.words.covered("monday", 2000))
        self.assertEqual(self.words.lemma("mondays"), "Monday")
        self.assertTrue(self.words.covered("two"))
        self.assertFalse(self.words.covered("two", 1000))

    def test_ambiguous_forms_use_most_frequent_lemma(self):
        for form, lemma in (("found", "find"), ("left", "leave"), ("wound", "wind")):
            with self.subTest(form=form):
                self.assertEqual(self.words.lemma(form), lemma)

    def test_inflections_map_to_lemma(self):
        for form, lemma in (
            ("went", "go"),
            ("children", "child"),
            ("studies", "study"),
            ("better", "good"),
            ("leaves", "leave"),
            ("women", "woman"),
        ):
            with self.subTest(form=form):
                self.assertEqual(self.words.lemma(form), lemma)

    def test_compound_covered_only_when_every_part_is_covered(self):
        self.assertTrue(self.words.covered("check-in"))
        self.assertFalse(self.words.covered("wi-fi"))
        self.assertFalse(self.words.covered("gluten-free"))

    def test_checksum_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("NGSL_12_stats.csv", "NGSL_12_lemmatized.csv", "NGSL_12_supplementary.csv", "checksums.json"):
                shutil.copy(ngsl.WORDLIST_DIR / name, Path(tmp) / name)
            (Path(tmp) / "NGSL_12_stats.csv").write_text("tampered\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ngsl.verify_checksums(Path(tmp))

    def test_missing_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(ngsl.WORDLIST_DIR / "checksums.json", Path(tmp) / "checksums.json")
            with self.assertRaises(FileNotFoundError):
                ngsl.verify_checksums(Path(tmp))


class TokenizerTests(unittest.TestCase):
    def test_contractions_and_clitics(self):
        for raw, expected in (
            ("Don't", "do"),
            ("I'm", "i"),
            ("it's", "it"),
            ("can't", "can"),
            ("we'll", "we"),
            ("students'", "students"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(ngsl.normalize_contraction(raw), expected)

    def test_speaker_labels_are_stripped(self):
        self.assertEqual(
            list(ngsl.iter_words("A: What time do you open?\nB: At nine.")),
            ["what", "time", "do", "you", "open", "at", "nine"],
        )

    def test_single_letter_labels_dropped_but_articles_and_pronoun_kept(self):
        self.assertEqual(
            list(ngsl.iter_words("Plan B for a day, I think")),
            ["plan", "for", "a", "day", "i", "think"],
        )

    def test_hyphenated_compound_stays_one_token(self):
        self.assertEqual(list(ngsl.iter_words("Is check-in open?")), ["is", "check-in", "open"])


class SummarizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words = ngsl.load_wordlist()

    def test_counts_and_missing_words(self):
        summary = ngsl.summarize(["the", "the", "thirst", "luggage"], self.words)
        self.assertEqual(summary["total"], {"tokens": 4, "token_types": 3, "lemma_types": 3})
        self.assertEqual(summary["all"]["tokens"], 3)
        self.assertEqual(summary["all"]["token_ratio"], 0.75)
        self.assertEqual(summary["top_1000"]["tokens"], 2)
        self.assertEqual(summary["top_2000"]["tokens"], 2)
        self.assertEqual(summary["missing"], [["luggage", 1]])

    def test_missing_can_be_omitted(self):
        summary = ngsl.summarize(["the"], self.words, include_missing=False)
        self.assertNotIn("missing", summary)

    def test_empty_input_is_zero_not_error(self):
        summary = ngsl.summarize([], self.words)
        self.assertEqual(summary["total"]["tokens"], 0)
        self.assertEqual(summary["all"]["token_ratio"], 0.0)


if __name__ == "__main__":
    unittest.main()
