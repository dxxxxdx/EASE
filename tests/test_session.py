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

    def test_persistent_error_keeps_retrying_until_success(self):
        self.camera.capture.side_effect = [ADBError("offline")] * 100 + [b"recovered"]
        self.stop.wait.side_effect = [False] * 100 + [True]
        on_frame = Mock()
        failure = Mock()
        self.session.run(self.stop, on_frame, on_failure=failure)
        self.assertEqual(self.camera.capture.call_count, 101)
        self.assertEqual([c.args[0] for c in failure.call_args_list], [1, 3])
        self.assertEqual(on_frame.call_args.args[0].png, b"recovered")
        self.assertLessEqual(self.session.log.warning.call_count, 2)

    def test_frame_processing_error_does_not_stop_capture(self):
        self.stop.wait.side_effect = [False, True]
        callback = Mock(side_effect=[RuntimeError("bad frame"), None])
        self.session.run(self.stop, callback)
        self.assertEqual(callback.call_count, 2)
        self.session.log.exception.assert_called_once()

    def test_stop_interrupts_retry(self):
        self.camera.capture.side_effect = ADBError("offline")
        self.stop.wait.return_value = True
        self.session.run(self.stop)
        self.stop.wait.assert_called_once_with(2.5)
        self.assertEqual(self.camera.capture.call_count, 1)

    def test_only_latest_five_frames_in_memory(self):
        self.camera.capture.side_effect = [bytes([n]) for n in range(9)]
        self.stop.wait.side_effect = [False] * 8 + [True]
        self.session.run(self.stop)
        frames = self.session.buffer.recent()
        self.assertEqual([frame.png for frame in frames], [bytes([n]) for n in (8, 7, 6, 5, 4)])
        self.assertTrue(all(frame.path is None for frame in frames))
        self.camera.save.assert_not_called()
