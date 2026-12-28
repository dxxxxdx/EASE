import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from ease.capture import Frame, FrameBuffer, ScreenshotHistory
from ease.capture.snapshot import save_snapshot
from tests.test_capture import PNG


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.buffer = FrameBuffer(keep=8)
        self.start = datetime(2026, 12, 28, 5, 1, 2, 123456).astimezone()

    def push(self, n):
        self.buffer.push(Frame(bytes([n]), self.start + timedelta(seconds=n)), 8)

    def test_click_freezes_latest_five_and_preserves_rotation(self):
        for n in range(8):
            self.push(n)
        frozen = self.buffer.recent()
        self.push(8)
        batch = save_snapshot(frozen, self.directory)
        second = save_snapshot(frozen, self.directory)
        self.assertNotEqual(batch, second)
        history = ScreenshotHistory(self.directory)
        for _ in range(6):
            history.store(PNG)
        self.assertEqual(len(history.recent()), 5)
        frames = [Frame.load(p) for p in sorted(batch.glob("*.png"))]
        self.assertEqual([f.png for f in frames], [bytes([n]) for n in range(3, 8)])
        self.assertEqual(frames[-1].time, self.start + timedelta(seconds=7))
        self.assertEqual(len(list(second.glob("*.png"))), 5)

    def test_fewer_frames_and_empty(self):
        with self.assertRaises(ValueError):
            save_snapshot([], self.directory)
        self.assertEqual(list(self.directory.iterdir()), [])
        frame = Frame(PNG)
        batch = save_snapshot([frame], self.directory)
        item, = batch.iterdir()
        self.assertEqual(item.read_bytes(), PNG)
        self.assertIsNone(frame.path)

    def test_failed_batch_does_not_publish_partial_output(self):
        self.push(1)
        with patch.object(Path, "rename", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                save_snapshot(self.buffer.recent(), self.directory)
        self.assertEqual(list((self.directory / "snapshots").iterdir()), [])
        self.assertEqual(len(self.buffer.recent()), 1)
