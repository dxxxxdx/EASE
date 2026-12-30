"""以临时 Unix 套接字和假手机验证前后台隔离，不启动真实 ADB 或 systemd。"""

import logging
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

from ease.daemon.collector import Collector
from ease.daemon.ipc import request, single_collector
from ease.daemon.server import Server
from ease.device import ADBClient
from ease.game.store import EggStore
from tests.test_capture import PNG


class ServiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "collector.sock"
        self.store = EggStore(self.path.parent / "test.db")
        self.log = logging.Logger("daemon-test")
        self.collector = Collector(self.store, self.log, client=ADBClient(), filter_logger=Mock())
        self.server = Server(self.path, self.collector)
        self.thread = Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        self.thread.start()
        self.addCleanup(self.cleanup_server)

    def cleanup_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.collector.close()

    def call(self, command="status", **options):
        return request(command, path=self.path, **options)

    def wait_for(self, predicate):
        end = time.monotonic() + 3
        while time.monotonic() < end:
            if predicate():
                return
            time.sleep(.02)
        self.fail("采集状态未按时更新")

    def test_single_instance_and_permissions(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with single_collector(self.path):
            with self.assertRaisesRegex(RuntimeError, "已经在运行"):
                with single_collector(self.path):
                    self.fail("不应允许第二个采集器")

    def test_disconnected_window_does_not_stop_collection(self):
        def adb(*args, **kwargs):
            if args[0] == "devices":
                return b"test-device\tdevice"
            if args[2] == "get-state":
                return b"device"
            if args[2] == "shell":
                return b"POWER_SUPPLY_CAPACITY=67"
            self.shots += 1
            return PNG

        self.shots = 0
        with (patch.object(ADBClient, "run", side_effect=adb),
              patch("ease.game.live.GameMonitor")):
            self.call("capture", interval=.1)
            self.wait_for(lambda: self.shots >= 1)
            first, _ = self.call()
            # GUI 关窗时即使正在请求预览，也不能终止后台。
            with socket.socket(socket.AF_UNIX) as peer:
                peer.connect(str(self.path))
                peer.sendall(b'{"command":"status"}\n')
            self.wait_for(lambda: self.shots >= 6)
            current, frames = self.call()
            self.assertEqual(current["pid"], first["pid"])
            self.assertEqual(current["mode"], "capture")
            self.assertEqual(current["device"], "test-device")
            self.assertEqual(current["battery"]["percent"], 67)
            self.assertEqual(len(frames), 5)
            self.assertTrue(all(f.png == PNG for f in frames))
            with self.assertRaises(ValueError):
                self.call("capture")
            self.call("pause")
            self.wait_for(lambda: self.call()[0]["mode"] is None)
            _, cached = self.call()
            _, same = self.call(cached=cached)
            self.assertEqual(cached, same)
            self.call("capture", interval=.1)
            n = self.shots
            self.wait_for(lambda: self.shots > n)
            self.call("pause")
            self.wait_for(lambda: self.call()[0]["mode"] is None)

    def test_invalid_commands_and_missing_device(self):
        for args in ({"interval": 0}, {"keep": -1}):
            with self.assertRaises(ValueError):
                self.call("capture", **args)
        with self.assertRaises(ValueError):
            self.call("shutdown")
        with patch.object(ADBClient, "run", return_value=b""):
            self.call("capture")
            self.wait_for(lambda: self.call()[0]["waiting"])
            status, frames = self.call()
            self.assertEqual(status["mode"], "capture")
            self.assertEqual(frames, [])
            self.call("pause")
            self.wait_for(lambda: self.call()[0]["mode"] is None)

    def test_logs_are_incremental_and_bounded(self):
        for i in range(201):
            self.log.info("消息 %s", i)
        data, _ = self.call()
        self.assertEqual(len(data["logs"]), 200)
        latest = data["logs"][-1][0]
        self.assertFalse(self.call(pid=os.getpid(), since=latest)[0]["logs"])
        self.assertEqual(len(self.call(pid=-1, since=latest)[0]["logs"]), 200)
