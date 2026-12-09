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


class NewsTechPatternTests(unittest.TestCase):
    def test_hearsay_markers(self):
        for sentence in (
            "I read that the city is building a new subway line.",
            "I heard that the company is testing a new app.",
            "I saw that scientists made a battery that lasts longer.",
            "They say the new phone comes out next month.",
            "People say the new subway line opens in May.",
            "The news says prices will go up next year.",
            "The internet says the app collects personal data.",
            "This new app is said to sort photos automatically.",
            "Future robots are said to do more housework.",
            "Someone told me the new park opens in spring.",
            "It turns out the update fixed the battery problem.",
            "Apparently the library has a new online system.",
            "According to the news, prices will go up next year.",
            "I FOUND OUT THAT THE STORE NOW TAKES MOBILE PAYMENTS.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_en("narrative_news_tech", sentence))

    def test_plain_statements_are_rejected(self):
        for sentence in (
            "My phone updated last night, and the battery lasts longer.",
            "I think the new app is easy to use.",
            "The city opened a new library near my building.",
            "Technology changes the way we work.",
            "I watched the news for an hour.",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(passes_en("narrative_news_tech", sentence))

    def test_chinese_hearsay_markers(self):
        for sentence in (
            "听说新地铁今年年底开通。",
            "据报道，这家公司要出一款新手机。",
            "新闻上说下个月开始限行。",
            "朋友告诉我小区要装充电桩了。",
            "原来那个新功能早就能用了。",
            "网上说这款应用会收集个人信息。",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_zh("narrative_news_tech", sentence))
        for sentence in (
            "我觉得新手机比旧的好用。",
            "小区里的图书馆上周开门了。",
            "科技让工作更方便。",
            "我不太相信这条新闻。",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(passes_zh("narrative_news_tech", sentence))


class NeighborsCommunityPatternTests(unittest.TestCase):
    def test_concession_clause(self):
        for sentence in (
            "Although I've lived here for years, I still don't know my neighbors.",
            "Even though the building is old, the people here are friendly.",
            "My neighbor is noisy, though I have never complained.",
            "Though we only met last month, we already help each other.",
            "ALTHOUGH PARKING IS HARD, I LIKE THIS STREET.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_en("narrative_neighbors_community", sentence))

    def test_no_concession_is_rejected(self):
        for sentence in (
            "My neighbor helped me carry my bags yesterday.",
            "I get along well with the family next door.",
            "The community organized a party last weekend.",
            "We have lived here for ten years.",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(passes_en("narrative_neighbors_community", sentence))

    def test_chinese_concession_markers(self):
        for sentence in (
            "虽然小区有点旧，但是邻居都很热心。",
            "尽管楼层高，他还是每天爬楼梯。",
            "虽然物业反应慢，但问题最后还是解决了。",
            "虽说住得近，我们也很少见面。",
            "即使工作忙，我还是会参加社区活动。",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(passes_zh("narrative_neighbors_community", sentence))
        for sentence in (
            "邻居帮我收了快递。",
            "小区里新开了一家超市。",
            "我和隔壁的阿姨很熟。",
            "虽然我很忙。",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(passes_zh("narrative_neighbors_community", sentence))


if __name__ == "__main__":
    unittest.main()
