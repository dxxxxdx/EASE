import unittest
from unittest.mock import Mock, patch

from ease.capture import FrameBuffer
from ease.device import ADBClient, ADBError
from ease.game.live import run_live
from tests.test_capture import PNG


class LiveCaptureTest(unittest.TestCase):
    def run_steps(self, replies, ticks, serial=None):
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.side_effect = [False] * (ticks - 1) + [True]
        self.buffer = FrameBuffer()
        self.waiting = Mock()
        self.frames = []
        with (patch.object(ADBClient, "run", side_effect=replies) as adb,
              patch("ease.game.live.GameMonitor") as monitor):
            monitor.side_effect = lambda serial, *a, **kw: self.monitors.setdefault(serial, Mock(device=serial))
            self.monitors = {}
            run_live(ADBClient(), Mock(), Mock(), stop, serial=serial, buffer=self.buffer,
                     on_wait=self.waiting, on_frame=lambda dev, frame: self.frames.append(dev.serial))
            self.calls = [call.args for call in adb.call_args_list]
            self.assertEqual(len(self.calls), len(replies))

    def test_start_without_usb_and_skip_unavailable_phones(self):
        self.run_steps([
            b"List of devices attached\n", b"pending\tunauthorized\n", b"bad\toffline\n",
            b"pending\tunauthorized\nbad\toffline\nA\tdevice\nB\tdevice\n", b"device", PNG, PNG,
        ], 5)
        self.assertEqual(self.frames, ["A", "A"])
        self.assertEqual(self.calls[-1], ("-s", "A", "exec-out", "screencap", "-p"))
        self.assertEqual(self.monitors["A"].process.call_count, 2)
        self.monitors["A"].capture_failed.assert_not_called()

    def test_unplug_offline_replug_same_phone_and_switch(self):
        self.run_steps([
            b"A\tdevice", b"device", PNG, ADBError("disconnected"),
            b"", b"A\toffline", b"", b"A\tdevice", b"device", PNG,
            PNG[:-10], b"B\tdevice", b"device", PNG,
        ], 8)
        self.assertEqual(self.frames, ["A", "A", "B"])
        self.monitors["A"].capture_failed.assert_called_once()
        self.assertEqual(self.monitors["A"].process.call_count, 2)
        self.monitors["B"].process.assert_called_once()
        self.assertEqual(len(self.buffer.recent()), 3)

    def test_explicit_serial_waits_without_fallback(self):
        self.run_steps([b"B\tdevice", b"A\toffline\nB\tdevice",
                        b"B\tdevice\nA\tdevice", b"device", PNG], 3, serial="A")
        self.assertEqual(self.frames, ["A"])
        self.assertFalse(any("B" in args for args in self.calls))

    def test_daemon_error_during_handshake(self):
        self.run_steps([OSError("adb unavailable"), b"A\tdevice", ADBError("timeout"),
                        b"A\tdevice", b"device", PNG], 3)
        self.assertEqual(self.frames, ["A"])
