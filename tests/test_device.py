import subprocess
import unittest
from unittest.mock import patch

from ease.device import ADBClient, ADBError


class DeviceTest(unittest.TestCase):
    def setUp(self):
        self.client = ADBClient()

    def test_device_states(self):
        for state, message in [
            ("", "未发现"), ("unauthorized", "未授权"),
            ("offline", "离线"), ("no permissions", "权限"),
        ]:
            listing = b"List of devices attached\n"
            if state:
                listing += f"phone\t{state}\n".encode()
            with self.subTest(state=state), patch.object(ADBClient, "run", return_value=listing):
                with self.assertRaisesRegex(ADBError, message):
                    self.client.connect()

    @patch.object(ADBClient, "run")
    def test_select_phone(self, run):
        listing = b"List of devices attached\nA\tdevice\nB\tdevice\n"
        run.side_effect = [listing, listing, b"device\n"]
        with self.assertRaisesRegex(ADBError, "多台"):
            self.client.connect()
        self.assertEqual(self.client.connect("B").serial, "B")
        run.assert_called_with("-s", "B", "get-state")

    def test_timeout(self):
        with patch("ease.device.adb.subprocess.run", side_effect=subprocess.TimeoutExpired("adb", 10)):
            with self.assertRaisesRegex(ADBError, "超时"):
                self.client.devices()

    @patch.object(ADBClient, "run")
    def test_device_keeps_its_serial(self, run):
        run.side_effect = [b"phone1\tdevice\n", b"device\n", b"ok"]
        device = self.client.connect()
        self.assertEqual(device.run("get-state"), b"ok")
        run.assert_called_with("-s", "phone1", "get-state")
