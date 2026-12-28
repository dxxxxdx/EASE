"""验证 Tk 和 systemd 的交互，不修改本机用户服务或信号处理器。"""

import os
import signal
import socket
import tempfile
import unittest
from pathlib import Path
from queue import SimpleQueue
from unittest.mock import Mock, patch

from ease.ui.service import attach


class DesktopServiceTest(unittest.TestCase):
    def test_signal_queue_and_readiness_after_map(self):
        root = Mock()
        events = SimpleQueue()
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
            path = str(Path(tmp) / "notify")
            listener.bind(path)
            listener.setblocking(False)
            with patch.dict(os.environ, NOTIFY_SOCKET=path), patch("signal.signal") as register:
                attach(root, events)
                self.assertNotIn("NOTIFY_SOCKET", os.environ)
                handlers = dict(call.args for call in register.call_args_list)
                handlers[signal.SIGUSR1](signal.SIGUSR1, None)
                handlers[signal.SIGTERM](signal.SIGTERM, None)
                self.assertEqual(events.get_nowait(), ("present", None))
                self.assertEqual(events.get_nowait(), ("shutdown", None))
            root.winfo_ismapped.side_effect = [False, True]
            ready = root.after.call_args.args[1]
            ready()
            self.assertEqual(root.after.call_count, 2)
            with self.assertRaises(BlockingIOError):
                listener.recv(64)
            ready()
            self.assertEqual(listener.recv(64), b"READY=1")
