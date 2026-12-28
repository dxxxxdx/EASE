"""USB 调试连接。由系统 adb 负责发现手机和维护连接。"""

import subprocess
from dataclasses import dataclass


class ADBError(RuntimeError):
    """ADB 命令或设备状态异常。"""


@dataclass(slots=True)
class ADBClient:
    """负责 ADB 命令执行、设备发现和选择。"""

    executable: str = "adb"
    timeout: float = 10

    def run(self, *args: str, timeout: float | None = None) -> bytes:
        limit = self.timeout if timeout is None else timeout
        try:
            result = subprocess.run(
                [self.executable, *args], capture_output=True,
                timeout=limit, check=True,
            )
        except FileNotFoundError as exc:
            raise ADBError(f"找不到 {self.executable}，请安装 Android Platform Tools 并检查 PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise ADBError(f"ADB 命令超时（{limit:g} 秒）") from exc
        except subprocess.CalledProcessError as exc:
            message = exc.stderr.decode(errors="replace").strip()
            raise ADBError(message or f"ADB 命令失败，退出码 {exc.returncode}") from exc
        return result.stdout

    def devices(self) -> list[tuple[str, str]]:
        """列出序列号和状态，保留离线及未授权的设备。"""
        rows = self.run("devices").decode(errors="replace").splitlines()
        result = []
        for row in rows:
            if not row.strip() or row.startswith("List of devices attached"):
                continue
            fields = row.split(maxsplit=1)
            if len(fields) == 2:
                result.append((fields[0], fields[1].strip()))
        return result

    def connect(self, serial: str | None = None, *, first_ready: bool = False) -> ADBDevice:
        """选择一台已授权的手机，确认连接后返回绑定序列号的设备。"""
        found = self.devices()
        if serial is not None:
            found = [(name, state) for name, state in found if name == serial]
        elif first_ready and found:
            # 沿用 adb devices 的顺序。没有就绪设备时保留第一台的具体错误。
            ready = next((item for item in found if item[1] == "device"), found[0])
            found = [ready]
        if not found:
            target = f"设备 {serial}" if serial else "设备"
            raise ADBError(f"未发现{target}，请检查 USB 数据线和手机的 USB 调试设置")
        if len(found) > 1:
            raise ADBError("发现多台设备，请用 devices 查看列表，再用 -s 指定序列号")

        name, state = found[0]
        if state == "unauthorized":
            raise ADBError(f"{name} 未授权，请解锁手机并允许 USB 调试")
        if state == "offline":
            raise ADBError(f"{name} 离线，请重新连接 USB")
        if state.startswith("no permissions"):
            raise ADBError("没有 USB 访问权限，请检查当前用户的设备权限和 udev 规则")
        if state != "device":
            raise ADBError(f"{name} 当前不可用，状态为 {state}")
        device = ADBDevice(self, name)
        if device.run("get-state").strip() != b"device":
            raise ADBError(f"{name} 无法确认连接状态")
        return device


@dataclass(frozen=True, slots=True)
class ADBDevice:
    """绑定一台设备，所有命令都带上该设备的序列号。"""

    client: ADBClient
    serial: str

    def run(self, *args: str, **kwargs) -> bytes:
        return self.client.run("-s", self.serial, *args, **kwargs)
