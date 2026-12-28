import logging
import unittest
from unittest.mock import Mock, patch

from ease.capture import CaptureSession
from ease.device import ADBError


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.camera = Mock()
        self.camera.keep = 5
        self.camera.capture.return_value = b"frame"
        self.session = CaptureSession(self.camera, Mock(spec=logging.Logger))
        self.stop = Mock()
        self.stop.is_set.return_value = False

    @patch("ease.capture.session.monotonic")
    def test_interval_includes_capture_and_skips_missed_ticks(self, clock):
        clock.side_effect = [0, 0, .4, .5, 2.5, 5.8, 6]
        self.stop.wait.side_effect = [False, True]
        self.session.run(self.stop)
        self.assertEqual([c.args[0] for c in self.stop.wait.call_args_list], [2.0, 1.5])

    def test_failed_capture_is_skipped(self):
        self.camera.capture.side_effect = [ADBError("bad PNG"), b"good"]
        self.stop.wait.side_effect = [False, True]
        saved = Mock()
        self.session.run(self.stop, saved)
        self.assertEqual(saved.call_args.args[0].png, b"good")

    def test_persistent_error_stops(self):
        self.camera.capture.side_effect = ADBError("offline")
        self.stop.wait.return_value = False
        with self.assertRaisesRegex(ADBError, "连续 3 次"):
            self.session.run(self.stop)
        self.assertEqual(self.camera.capture.call_count, 3)

    def test_only_latest_five_frames_in_memory(self):
        self.camera.capture.side_effect = [bytes([n]) for n in range(9)]
        self.stop.wait.side_effect = [False] * 8 + [True]
        self.session.run(self.stop)
        frames = self.session.buffer.recent()
        self.assertEqual([frame.png for frame in frames], [bytes([n]) for n in (8, 7, 6, 5, 4)])
        self.assertTrue(all(frame.path is None for frame in frames))
        self.camera.save.assert_not_called()
