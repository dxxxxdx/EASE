import logging
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import Mock, patch

import numpy as np

from ease.game.monitor import GameMonitor
from ease.game.store import EggStore
from ease.vision import Box
from ease.vision.chat import Announcement, parse_line, read_lines
from ease.vision.recognizer import Reading, Recognizer


class ChatTest(unittest.TestCase):
    def test_system_messages_only(self):
        for tier in ("绝密", "永恒", "神圣", "宇宙", "神话", "传说"):
            line = f"★ 春日森林刷出了 {tier}蛋"
            self.assertEqual(parse_line(line, 0.88, True).egg, tier + "蛋")
            self.assertIsNone(parse_line(line, 0.42, True))
            self.assertIsNone(parse_line(line, 0.88, False))
        for line in ("<玩家>圣诞村刷出了神圣蛋", "我孵出了神圣蛋", "天亮了，野外入口已开放"):
            self.assertIsNone(parse_line(line, 1.0, True))

    def test_ignore_banner_and_arrival_even_in_chat(self):
        for line in ("天使守卫苏醒，圣光蛋已降临光暗区域！", "圣光蛋已降临光暗区域"):
            self.assertIsNone(parse_line(line, 1.0, True))
        reader = Recognizer()
        reader._ocr = Mock(return_value=([], None))
        frame = np.zeros((1116, 2480, 3), np.uint8)
        frame[90:135, 740:1830] = 255
        frame[12:117, 1065:1275] = reader.template[:, :, None]
        with patch("ease.vision.recognizer.cv2.imread", return_value=frame):
            reader.read(Path("banner.png"))
        chat = reader._ocr.call_args.args[0]
        self.assertEqual(chat.shape, (460, 720, 3))
        self.assertFalse(chat.any())

    def test_split_text(self):
        image = np.zeros((460, 720, 3), np.uint8)
        image[275:287, 3:17] = (255, 255, 80)
        lines = read_lines(image, [
            ([(359, 265), (469, 299)], "绝密蛋", 0.94),
            ([(43, 268), (374, 299)], "胡挑夹子王国刷出了", 0.89),
        ])
        self.assertEqual(lines, [Announcement("绝密蛋", "胡桃夹子王国", "胡挑夹子王国刷出了绝密蛋", 0.89, Box(43,265,469,299))])

    def test_template_and_dark_overlay(self):
        reader = Recognizer()
        frame = np.zeros((1116, 2480, 3), np.uint8)
        self.assertFalse(Reading(reader._home_match(frame)[0]).online)
        frame[12:117, 1065:1275] = reader.template[:, :, None]
        self.assertTrue(Reading(reader._home_match(frame)[0]).online)
        self.assertFalse(Reading(reader._home_match(frame // 2)[0]).online)


class MonitorTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = EggStore(Path(temp.name) / "test.db")
        self.log = Mock(spec=logging.Logger)
        self.monitor = GameMonitor("phone", self.store, self.log, filter_logger=Mock())
        self.frame = Path("20261227_232008_537133.png")
        self.rare = Announcement("神圣蛋", "光", "光刷出了神圣蛋", 0.96)
        self.events = Queue()
        handlers = patch.multiple("ease.hooks", on_sacred_egg=self.events.put,
                                  on_disconnect=self.events.put)
        handlers.start()
        self.addCleanup(handlers.stop)

    def test_sacred_callback_and_restart(self):
        reading = Reading(.99, (self.rare, self.rare, Announcement("永恒蛋", "光", "", .94)))
        self.monitor.observe(self.frame, reading)
        event = self.events.get(timeout=2)
        self.assertEqual(event.egg, "神圣蛋")
        self.assertEqual(event.time.strftime("%T"), "23:20:08")
        again = GameMonitor("phone", EggStore(self.store.path), self.log, filter_logger=Mock())
        self.assertFalse(again.observe(Path("20261227_232011_000000.png"), reading).new_events)
        self.assertTrue(self.events.empty())
        later = Path("20261227_232508_537133.png")
        again.observe(later, reading)
        self.assertEqual(self.events.get(timeout=2).screenshot, later)
        self.assertEqual(self.store.totals(), {"神圣蛋": 2, "永恒蛋": 2})

    def test_fixed_five_minute_window(self):
        self.monitor.live = False
        reading = Reading(.99, (self.rare,))
        self.monitor.observe(self.frame, reading)
        for name in ("232010", "232342", "232507"):
            update = self.monitor.observe(Path(f"20261227_{name}_537133.png"), reading)
            self.assertEqual(update.new_events, ())
        second = self.monitor.observe(Path("20261227_232508_537133.png"), reading)
        self.assertEqual(len(second.new_events), 1)
        self.assertEqual(self.store.totals(), {"神圣蛋": 2})

    def test_different_regions_count_separately(self):
        self.monitor.live = False
        other = Announcement("神圣蛋", "暗", "暗刷出了神圣蛋", .98)
        self.monitor.observe(self.frame, Reading(.95, (self.rare, other)))
        self.assertEqual(self.store.totals(), {"神圣蛋": 2})

    def test_missing_and_recovery(self):
        def frame(score):
            return self.monitor.observe(self.frame, Reading(score)).state
        self.assertEqual([frame(s) for s in (0, .9, 0, 0)], ["pending", "online", "pending", "pending"])
        self.assertTrue(self.events.empty())
        self.assertEqual(frame(0), "lost")
        self.assertEqual(self.events.get(timeout=2).reason, "home_missing")
        self.assertEqual(frame(0), "lost")
        self.monitor.capture_failed("offline")
        self.assertTrue(self.events.empty())
        self.assertEqual(frame(.96), "online")
        self.monitor.capture_failed("offline")
        self.assertEqual(self.events.get(timeout=2).reason, "capture_failed")

    def test_replay_does_not_send_callbacks(self):
        self.monitor.live = False
        self.monitor.observe(self.frame, Reading(.99, (self.rare,)))
        self.monitor.capture_failed("offline")
        self.assertTrue(self.events.empty())
        self.assertEqual(self.store.totals(), {"神圣蛋": 1})

    def test_ocr_failure_is_not_disconnect(self):
        for _ in range(4):
            self.monitor.observe(self.frame, Reading(.98, ocr_error="test"))
        self.assertTrue(self.events.empty())
        self.assertEqual(self.store.totals(), {})


class MemoryMonitorTest(unittest.TestCase):
    def test_common_threshold(self):
        for score, ok in [(0.74999, False), (0.75, True), (0.751, True)]:
            self.assertEqual(Reading(score).online, ok)
            self.assertEqual(bool(parse_line("光刷出了神圣蛋", score, True)), ok)

    def test_scaled_chat_coordinates_and_separate_notice(self):
        from ease.capture import Frame
        import cv2
        reader = Recognizer()
        reader._ocr = Mock(return_value=([(
            [(6, 154), (582, 154), (582, 188), (6, 188)],
            "天使守卫苏醒，圣光蛋已降临光暗区域！", 0.75
        )], None))
        data = cv2.imencode(".png", np.zeros((558, 1240, 3), np.uint8))[1].tobytes()
        frame = Frame(data)
        with patch.object(reader, "_home_match", return_value=(0.75, None)):
            result = reader.read(frame)
        self.assertEqual(result.announcements[0].box, Box(3, 77, 291, 94))
        self.assertTrue(result.announcements[0].is_notice)
        with tempfile.TemporaryDirectory() as root:
            store = EggStore(Path(root) / "test.db")
            monitor = GameMonitor("test", store, Mock(), live=False)
            monitor.observe(frame, result)
            modified = store.path.stat().st_mtime_ns
            self.assertFalse(monitor.observe(frame, result).new_events)
            self.assertEqual(store.path.stat().st_mtime_ns, modified)
            self.assertEqual(store.totals(), {})
            self.assertEqual(store.recent(), [])
            record, = store.recent(notices=True)
            self.assertEqual(record[:6], (frame.time.strftime("%F %T"), "圣光蛋", "光暗区域",
                                          "75.0%", "(3,77)–(291,94)", "1240 × 558"))
