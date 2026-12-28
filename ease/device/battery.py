"""只读电池遥测。读数仅交给 GUI，读取失败不影响截图和报警。"""

from dataclasses import dataclass
from datetime import datetime
from time import monotonic

from .adb import ADBDevice, ADBError


# 使用固定的只读命令，只取需要的字段。部分 ROM 不允许 shell 读取 sysfs。
_QUERY = (
    "grep -E '^POWER_SUPPLY_(CAPACITY|STATUS|POWER_NOW|CURRENT_NOW|VOLTAGE_NOW)=' "
    "/sys/class/power_supply/battery/uevent 2>/dev/null || dumpsys battery"
)
_STATES = {
    "Charging": "充电中", "2": "充电中",
    "Discharging": "放电中", "3": "放电中",
    "Not charging": "未充电", "4": "未充电",
    "Full": "已充满", "5": "已充满",
}


@dataclass(frozen=True, slots=True)
class BatteryReading:
    percent: int | None
    watts: float | None
    status: str
    time: datetime

    @classmethod
    def parse(cls, data: bytes):
        fields = {}
        for line in data.decode(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("POWER_SUPPLY_"):
                key, _, value = line.removeprefix("POWER_SUPPLY_").partition("=")
            else:
                key, _, value = line.partition(":")
            fields[key] = value.strip()

        def number(key):
            value = fields.get(key, "")
            try:
                return int(value)
            except ValueError:
                return None

        percent = number("CAPACITY")
        if percent is None:
            level, scale = number("level"), number("scale")
            if level is not None and scale and 0 <= level <= scale:
                percent = round(level * 100 / scale)
        if percent is not None and not 0 <= percent <= 100:
            percent = None

        # 显示电池端功率的大小，充放电方向采用设备报告的状态。
        # 不同 ROM 的电流正负号约定不同，充电上限也不能当作实时功率。
        power = number("POWER_NOW")
        watts = None
        if power is not None:
            watts = abs(power) / 1_000_000
        else:
            voltage, current = number("VOLTAGE_NOW"), number("CURRENT_NOW")
            if voltage is not None and voltage > 0 and current is not None:
                watts = abs(voltage * current) / 1_000_000_000_000
        status = _STATES.get(fields.get("STATUS", fields.get("status")), "")
        return cls(percent, watts, status, datetime.now().astimezone())


class BatteryReader:
    """跟随已有采集任务取样。高帧率时限制额外的 ADB 调用。"""

    def __init__(self, device: ADBDevice):
        self.device = device
        self.next_read = 0.0

    def poll(self) -> BatteryReading | None:
        now = monotonic()
        if now < self.next_read:
            return None
        self.next_read = now + 2.0
        try:
            data = self.device.run("shell", _QUERY, timeout=1.0)
        except (OSError, ADBError):
            # 超时不重试连接，下一帧正常采集时再检查。
            data = b""
        return BatteryReading.parse(data)
