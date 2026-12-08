import unittest

from pack_patterns import passes_en, passes_zh


class CausativePatternTests(unittest.TestCase):
    def test_serviced_with_have_and_get(self):
        for sentence in (
            "He had his car serviced over the weekend.",
            "I have my car serviced every year.",
            "She has her car serviced regularly.",
            "We get our car serviced here.",
            "He gets his car serviced every year.",
            "They got their car serviced yesterday.",
            "I'm getting my car serviced tomorrow.",
            "Can I get it serviced here?",
            "We had them serviced yesterday.",
            "He had the old family car serviced.",
            "HE HAD HIS CAR SERVICED.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_en("causative", sentence))

    def test_serviced_without_causative_object_is_rejected(self):
        for sentence in (
            "He serviced his car over the weekend.",
            "He has serviced his car.",
            "He has already serviced his car.",
            "His car has been serviced.",
            "His car got serviced yesterday.",
            "His car is being serviced.",
            "He asked the mechanic to service his car.",
            "He had his car service yesterday.",
            "He had his car servicing yesterday.",
            "He had his car servicedness yesterday.",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(passes_en("causative", sentence))

    def test_existing_causative_examples_remain_valid(self):
        for sentence in (
            "I had my hair cut yesterday.",
            "Can you get it fixed?",
            "He called to have water delivered.",
            "He had his car checked over the weekend.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_en("causative", sentence))

    def test_maintenance_source_remains_valid(self):
        self.assertTrue(passes_zh("causative", "周末他把车送去保养了。"))


class MixedConditionalPatternTests(unittest.TestCase):
    def test_past_condition_with_present_result(self):
        for sentence in (
            "If we hadn't left the keys at home, we could get in now.",
            "If we hadn't left the keys at home, we would be inside by now.",
            "If I had studied medicine, I would be a doctor now.",
            "If she had taken the job, she might live in Shanghai today.",
            "If you had listened to me, you wouldn't be in trouble now.",
            "If he had never moved abroad, he could still see his parents every week.",
            "IF WE HADN'T LEFT THE KEYS AT HOME, WE COULD GET IN NOW.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_en("mixed_conditional", sentence))

    def test_other_conditionals_are_rejected(self):
        for sentence in (
            "If we hadn't left the keys at home, we would have gotten in by now.",
            "If we had not left the keys at home, we would not have waited.",
            "If I had more money, I would buy it.",
            "If I had a car, I could drive you there.",
            "If it rains, we will stay home.",
            "We could get in now.",
            "If we had left earlier, we arrived on time.",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(passes_en("mixed_conditional", sentence))

    def test_chinese_present_result_marker(self):
        self.assertTrue(passes_zh("mixed_conditional", "如果钥匙没忘在家里，我们现在就能进门了。"))
        self.assertTrue(passes_zh("mixed_conditional", "要是当时学了医，我现在就是医生了。"))
        self.assertFalse(passes_zh("mixed_conditional", "如果昨天早点出门就不会迟到了。"))

    def test_third_conditional_sentence_unchanged(self):
        self.assertTrue(passes_en("third_conditional", "If we hadn't left the keys at home, we would have gotten in by now."))
        self.assertFalse(passes_en("third_conditional", "If we hadn't left the keys at home, we could get in now."))


if __name__ == "__main__":
    unittest.main()
