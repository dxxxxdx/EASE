#!/usr/bin/env python3
"""EASE 可选 ADB 调节工具。默认只读。用同一台主机、同一用户和 USB 连接恢复。"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

MODE = "screen_brightness_mode"
LIGHT = "screen_brightness"
MIN = "min_refresh_rate"
PEAK = "peak_refresh_rate"
KEYS = (MODE, LIGHT, MIN, PEAK)


def adb(*args):
    r = subprocess.run(["adb", *args], text=True, capture_output=True, timeout=10)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip() or "ADB 执行失败")
    return r.stdout.strip()


def number(s):
    return isinstance(s, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", s)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", nargs="?", choices=("status", "on", "off"), default="status")
    p.add_argument("-s", "--serial", help="多台手机时指定 USB 序列号")
    opt = p.parse_args()
    serial = adb(*(["-s", opt.serial] if opt.serial else []), "get-serialno")
    if not serial or serial == "unknown":
        raise RuntimeError("请接入一台已授权的 USB 手机")
    target = ("-s", serial, "shell")
    user = adb(*target, "am", "get-current-user")
    if not user.isdigit():
        raise RuntimeError("无法确认手机当前用户")
    print("设备", serial, "Android 用户", user)
    tag = hashlib.sha256(f"{serial}/{user}".encode()).hexdigest()[:24]
    path = Path.home() / ".local" / "state" / "ease" / f"display-{tag}.json"

    def setting(op, key, *values):
        return adb(*target, "settings", "--user", user, op, "system", key, *values)

    def write(key, value):
        if value == "null":
            setting("delete", key)
        else:
            setting("put", key, value)
        actual = setting("get", key)
        if actual != value and not (number(actual) and number(value) and float(actual) == float(value)):
            raise RuntimeError(f"{key} 写入后读到 {actual}，预期 {value}")

    def restore():
        saved = json.loads(path.read_text())
        if not isinstance(saved, dict) or not saved or any(
            k not in KEYS or (v != "null" and not number(v)) for k, v in saved.items()
        ):
            raise RuntimeError("备份格式异常，停止恢复")
        errors = []
        for key in reversed(KEYS):
            if key in saved:
                try:
                    write(key, saved[key])
                except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                    errors.append(str(exc))
        if errors:
            raise RuntimeError("恢复未完成，保留备份。请重连后执行 off。 " + " / ".join(errors))
        path.unlink()
        print("原设置已恢复")

    if opt.action == "off":
        if path.exists():
            restore()
        else:
            print("当前手机和用户没有待恢复的备份，未改动设置")
        return

    old = {k: setting("get", k) for k in KEYS}
    for key, value in old.items():
        print(key, value)
    if path.exists():
        print("已有备份", path, "请用 off 恢复。不会覆盖原值。")
        return
    if opt.action == "status":
        return
    if (old[MODE] not in ("0", "1", "null") or not old[LIGHT].isdigit()
            or any(old[k] != "null" and not number(old[k]) for k in (MIN, PEAK))):
        raise RuntimeError("设备返回的显示设置无法安全备份，已取消")

    new = {MODE: "0", LIGHT: str(min(10, int(old[LIGHT])))}
    if old[MIN] != "null" and float(old[MIN]) > 60:
        new[MIN] = "60.0"
    if old[PEAK] == "null" or float(old[PEAK]) > 60:
        new[PEAK] = "60.0"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        json.dump({k: old[k] for k in new}, f)
    print("原值已备份", path)
    try:
        for key, value in new.items():
            write(key, value)
            print("已写入", key, value)
    except (Exception, KeyboardInterrupt):
        print("写入中断，尝试恢复原值", file=sys.stderr)
        restore()
        raise
    print("请核对实际亮度、刷新率和 EASE 预览。恢复时运行 off。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
