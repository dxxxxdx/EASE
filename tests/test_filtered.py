import io
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import numpy as np

from ease.game.monitor import GameMonitor
from ease.game.store import EggStore
from ease.vision.chat import Announcement, read_lines
from ease.vision.recognizer import Reading


class FilterLogTest(unittest.TestCase):
    def test_filter_log_reasons_and_suppression(self):
        with TemporaryDirectory() as root:
            stream = io.StringIO()
            filtered = logging.Logger("filter-test")
            filtered.addHandler(logging.StreamHandler(stream))
            store = EggStore(Path(root) / "test.db")
            monitor = GameMonitor("demo", store, Mock(), filter_logger=filtered)
            frame = Path("20261227_232008_537133.png")
            rejected = []
            read_lines(np.zeros((460, 720, 3)), [
                ([(10, 210), (150, 245)], "未知刷出了神圣蛋", .74),
                ([(10, 310), (170, 341)], "天亮了", .97),
            ], rejected)
            msg = Announcement("永恒蛋", "圣诞村", "圣诞村刷出了永恒蛋", .98)
            for _ in range(4):
                monitor.observe(frame, Reading(.95, (msg,), rejected=tuple(rejected)))
            monitor.observe(frame, Reading(.99, ocr_error="模型异常"))
            records = [json.loads(line) for line in stream.getvalue().splitlines()]
            self.assertEqual([r["reason"] for r in records],
                             ["文字置信度不足", "缺少彩色星号", "五分钟内重复", "OCR 异常"])
            self.assertEqual(records[0]["bbox"], [10, 210, 150, 245])
            self.assertEqual(records[0]["threshold"], .75)
            self.assertEqual(records[-1]["level"], "ERROR")
            self.assertEqual(store.totals(), {"永恒蛋": 1})
