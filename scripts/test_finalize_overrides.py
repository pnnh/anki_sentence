import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

import generate_packs


RAW = {
    "uid": "grammar_third_conditional-test0001",
    "scene": "grammar_third_conditional",
    "zh": "如果钥匙没忘在家里，我们现在就能进门了。",
    "en": "If we hadn't left the keys at home, we would have gotten in by now.",
    "pack": "grammar",
    "pattern": "third_conditional",
    "tags": ["pack::grammar", "pattern::third_conditional"],
}


class FinalizeOverrideTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.raw_dir = root / "raw"
        self.polished_dir = root / "polished"
        self.final_dir = root / "final"
        self.raw_dir.mkdir()
        self.polished_dir.mkdir()
        (self.raw_dir / "grammar_third_conditional.jsonl").write_text(
            json.dumps(RAW, ensure_ascii=False) + "\n", encoding="utf-8")
        self.overrides = root / "overrides.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_finalize(self, overrides):
        self.overrides.write_text(json.dumps(overrides, ensure_ascii=False), encoding="utf-8")
        args = Namespace(raw_dir=str(self.raw_dir), polished_dir=str(self.polished_dir),
                         final_dir=str(self.final_dir))
        with mock.patch.object(generate_packs, "OVERRIDES", self.overrides), \
                mock.patch("builtins.print"):
            generate_packs.finalize(args)
        lines = (self.final_dir / "grammar_third_conditional.jsonl").read_text(encoding="utf-8").splitlines()
        return json.loads(lines[0])

    def test_string_override_only_replaces_english(self):
        rec = self.run_finalize({RAW["uid"]: "If we had not left the keys, we would have gotten in."})
        self.assertEqual(rec["en"], "If we had not left the keys, we would have gotten in.")
        self.assertEqual(rec["pattern"], "third_conditional")
        self.assertEqual(rec["tags"], ["pack::grammar", "pattern::third_conditional"])
        self.assertTrue(rec["manual_override"])

    def test_dict_override_retargets_pattern_and_tag(self):
        rec = self.run_finalize({RAW["uid"]: {
            "en": "If we hadn't left the keys at home, we could get in now.",
            "pattern": "mixed_conditional",
        }})
        self.assertEqual(rec["en"], "If we hadn't left the keys at home, we could get in now.")
        self.assertEqual(rec["pattern"], "mixed_conditional")
        self.assertEqual(rec["tags"], ["pack::grammar", "pattern::mixed_conditional"])
        self.assertTrue(rec["manual_override"])
        self.assertEqual(rec["zh"], RAW["zh"])
        self.assertEqual(rec["uid"], RAW["uid"])

    def test_dict_override_without_pattern_keeps_target(self):
        rec = self.run_finalize({RAW["uid"]: {"en": "If we had not left the keys, we would have gotten in."}})
        self.assertEqual(rec["pattern"], "third_conditional")
        self.assertEqual(rec["tags"], ["pack::grammar", "pattern::third_conditional"])


if __name__ == "__main__":
    unittest.main()
