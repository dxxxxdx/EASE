"""左侧聊天与同高度的场景文字必须分开解析。"""

import unittest

import numpy as np

from ease.vision import Box
from ease.vision.chat import read_lines


def fragment(left, right, text, score, top=359):
    return (np.array([(left, top), (right, top), (right, top + 44), (left, top + 44)]),
            text, score)


class ChatLayoutTest(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((460, 720, 3), np.uint8)
        self.image[375:387, 5:20] = (255, 255, 40)
        self.image[431:443, 5:20] = (255, 255, 40)

    def test_two_regions_and_unrelated_label(self):
        for text, score in [("史前刷出了绝密蛋", .99406), ("史前刷出了 绝密蛋", .94721)]:
            with self.subTest(text=text):
                rejected = []
                found = read_lines(self.image, [
                    fragment(660, 719, "出售", .999, 365),
                    fragment(34, 473, "胡桃夹子王国刷出了绝密蛋", .99843, 415),
                    fragment(35, 338, text, score),
                ], rejected)
                self.assertEqual([(a.region, a.egg) for a in found],
                                 [("史前", "绝密蛋"), ("胡桃夹子王国", "绝密蛋")])
                self.assertEqual(found[0].box, Box(35, 359, 338, 403))
                self.assertEqual(found[0].confidence, score)
                self.assertEqual(found[0].text, text)
                self.assertEqual([(r.text, r.reason) for r in rejected], [("出售", "非聊天行位置")])

    def test_split_message_keeps_only_its_own_scores(self):
        found = read_lines(self.image, [
            fragment(35, 213, "史前刷出了", .97),
            fragment(237, 338, "绝密蛋", .89),
            fragment(669, 719, "出售红", .46),
        ])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].confidence, .89)
        self.assertEqual(found[0].box, Box(35, 359, 338, 403))

    def test_no_fuzzy_matching_or_join_across_empty_space(self):
        for parts in [
            [fragment(3, 338, "吉史前刷出了绝密蛋", .45995)],
            [fragment(35, 400, "史前刷出了绝密蛋出售", .99)],
            [fragment(35, 338, "史前刷出了绝密蛋", .99), fragment(341, 410, "出售", .99)],
            [fragment(35, 211, "史前刷出了", .99), fragment(590, 698, "绝密蛋", .99)],
            [fragment(35, 211, "史前刷出了", .99), fragment(222, 338, "绝密蛋", .74)],
        ]:
            with self.subTest(parts=parts):
                self.assertEqual(read_lines(self.image, parts), [])
