"""同一帧按播报行计数，连续帧按五分钟窗口去重。"""

import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from ease.capture import Frame
from ease.game.monitor import GameMonitor
from ease.game.store import EggStore
from ease.vision import Box
from ease.vision.chat import Announcement, read_lines
from ease.vision.recognizer import Reading


class MultipleRowsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = EggStore(Path(tmp.name) / "test.db")
        self.monitor = GameMonitor("phone", self.store, Mock(), live=False)
        self.upper = Announcement("绝密蛋", "史前", "史前刷出了绝密蛋", .99, Box(35, 359, 338, 403))
        self.lower = replace(self.upper, box=Box(35, 415, 338, 459))

    def observe(self, seconds, *lines):
        frame = Frame(b"", datetime(2026, 12, 28, 12) + timedelta(seconds=seconds))
        return self.monitor.observe(frame, Reading(.99, lines)).new_events

    def test_two_actual_chat_rows_persist_separate_boxes(self):
        image = np.zeros((460, 720, 3), np.uint8)
        boxes = []
        for y in (359, 415):
            image[y+14:y+30, 5:20] = (255, 255, 40)
            boxes.append(([(35, y), (338, y+44)], self.upper.text, .99))
        lines = read_lines(image, boxes)
        events = self.observe(0, *lines)
        self.assertEqual([e.box for e in events], [self.upper.box, self.lower.box])
        self.assertEqual(self.store.totals(), {"绝密蛋": 2})
        self.assertEqual({r[4] for r in self.store.recent()}, {str(e.box) for e in events})
        self.assertEqual(self.observe(0, *lines), ())

    def test_one_then_two_then_scrolled_or_fewer(self):
        self.assertEqual(len(self.observe(0, self.upper)), 1)
        self.assertEqual(len(self.observe(2.5, self.upper, self.lower)), 1)
        self.monitor = GameMonitor("phone", EggStore(self.store.path), Mock(), live=False)
        scrolled = replace(self.upper, box=Box(36, 303, 339, 347))
        self.assertEqual(self.observe(5, scrolled, self.upper), ())
        self.assertEqual(self.observe(8, scrolled), ())
        self.assertEqual(self.store.totals(), {"绝密蛋": 2})

    def test_same_box_and_missing_box_do_not_add_rows(self):
        unknown = replace(self.upper, box=None)
        self.assertEqual(len(self.observe(0, self.upper, self.upper, unknown)), 1)
        self.assertEqual(self.observe(2, unknown, self.upper), ())
        self.assertEqual(len(self.observe(3, self.upper, self.upper, self.lower)), 1)

    def test_both_count_again_after_five_minutes(self):
        pair = self.upper, self.lower
        self.assertEqual(len(self.observe(0, *pair)), 2)
        self.assertEqual(self.observe(299.99, *pair), ())
        self.assertEqual(len(self.observe(300, *pair)), 2)
        self.assertEqual(self.store.totals(), {"绝密蛋": 4})

    def test_other_tiers_are_independent_and_notices_still_merge(self):
        other = replace(self.upper, egg="永恒蛋", text="史前刷出了永恒蛋")
        notice = replace(self.lower, egg="圣光蛋", is_notice=True, region="光暗区域")
        self.observe(0, self.upper, self.lower, other, notice, replace(notice, box=self.upper.box))
        self.assertEqual(self.store.totals(), {"绝密蛋": 2, "永恒蛋": 1})
        self.assertEqual(len(self.store.recent(notices=True)), 1)
