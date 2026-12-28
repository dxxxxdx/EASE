import unittest
from unittest.mock import Mock, patch

from ease.device import ADBDevice, ADBError, BatteryReader, BatteryReading


class BatteryTest(unittest.TestCase):
    def test_redmagic(self):
        sample = BatteryReading.parse(b"""POWER_SUPPLY_STATUS=Charging
POWER_SUPPLY_CAPACITY=32
POWER_SUPPLY_CURRENT_NOW=-500000
POWER_SUPPLY_VOLTAGE_NOW=7400000
POWER_SUPPLY_POWER_NOW=-3789000""")
        self.assertEqual(sample.percent, 32)
        self.assertAlmostEqual(sample.watts, 3.789)
        self.assertEqual(sample.status, "充电中")

    def test_voltage_current_fallback(self):
        sample = BatteryReading.parse(b"POWER_SUPPLY_VOLTAGE_NOW=4000000\nPOWER_SUPPLY_CURRENT_NOW=-750000")
        self.assertAlmostEqual(sample.watts, 3.0)
        self.assertIsNone(sample.percent)

    def test_dumpsys_is_not_actual_wattage(self):
        sample = BatteryReading.parse(b""" level: 120
 scale: 200
 status: 3
 Max charging current: 900000
 Max charging voltage: 5000000""")
        self.assertEqual(sample.percent, 60)
        self.assertEqual(sample.status, "放电中")
        self.assertIsNone(sample.watts)

    def test_zero_and_invalid_readings(self):
        sample = BatteryReading.parse(b"POWER_SUPPLY_CAPACITY=0\nPOWER_SUPPLY_POWER_NOW=0")
        self.assertEqual((sample.percent, sample.watts), (0, 0))
        for data in (b"", b"denied", b"POWER_SUPPLY_CAPACITY=104\nPOWER_SUPPLY_POWER_NOW=bad"):
            sample = BatteryReading.parse(data)
            self.assertIsNone(sample.percent)
            self.assertIsNone(sample.watts)

    @patch("ease.device.battery.monotonic", side_effect=[10, 10.2, 12.5])
    def test_poll_limit_and_timeout_recovery(self, _):
        client = Mock()
        client.run.side_effect = [ADBError("timeout"), b"POWER_SUPPLY_CAPACITY=39"]
        reader = BatteryReader(ADBDevice(client, "phone"))
        self.assertIsNone(reader.poll().percent)
        self.assertIsNone(reader.poll())
        self.assertEqual(reader.poll().percent, 39)
        self.assertEqual(client.run.call_count, 2)
        self.assertEqual(client.run.call_args.args[:3], ("-s", "phone", "shell"))
        self.assertEqual(client.run.call_args.kwargs, {"timeout": 1.0})
