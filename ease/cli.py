"""EASE 基础工具入口。"""

import argparse
import sys
from threading import Event
from pathlib import Path

from .capture import CaptureSession, ScreenshotService
from .core.logger import get_logger
from .device import ADBClient, ADBError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EASE 手机连接与截图工具。无参数时启动 Tk 管理台。")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("devices", help="列出设备及授权状态")
    for name, help_text in [("connect", "检查 USB 连接"), ("screenshot", "每 2.5 秒截图，内存保留最近 5 张")]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument("-s", "--serial", help="多设备时指定 ADB 序列号")
        if name == "screenshot":
            command.add_argument("--once", action="store_true", help="手动截一张并保存 PNG")
    analyze = commands.add_parser("analyze", help="只读识别本地截图，不记录统计或触发回调")
    analyze.add_argument("images", nargs="+", type=Path)
    return parser


def main() -> int:
    if len(sys.argv) == 1:
        from .ui.dashboard import launch
        return launch()

    args = build_parser().parse_args()
    adb = ADBClient()

    try:
        log = get_logger()
    except OSError as exc:
        print(f"无法初始化本地日志，{exc}", file=sys.stderr)
        return 1

    try:
        if args.command == "devices":
            found = adb.devices()
            if not found:
                log.info("未发现 ADB 设备")
            for name, state in found:
                log.info("%s  %s", name, state)
            return 0

        if args.command == "analyze":
            from .vision.recognizer import Recognizer
            from .game.monitor import frame_time
            reader = Recognizer()
            failed = False
            for path in args.images:
                reading = reader.read(path)
                log.info("%s  %s  回家匹配 %.2f  %s", frame_time(path).strftime("%F %T"),
                         path.name, reading.home_score, "在线" if reading.online else "未见回家")
                if reading.ocr_error:
                    log.error("OCR 失败，%s", reading.ocr_error)
                    failed = True
                for item in reading.announcements:
                    log.info("  %s · %s · %s · %.1f%% · %s · %d×%d",
                             "公告" if item.is_notice else "刷新", item.region, item.egg,
                             item.confidence * 100, item.box, *reading.size)
            return int(failed)

        device = adb.connect(args.serial)
        log.info("已连接设备 %s", device.serial)
        if args.command == "screenshot":
            from .game.monitor import GameMonitor
            from .game.store import EggStore
            monitor = GameMonitor(device.serial, EggStore(), log)
            camera = ScreenshotService(device)
            if args.once:
                path = camera.save()
                log.info("截图已保存到 %s", path)
                log.info("%s", monitor.process(path).message)
            else:
                session = CaptureSession(camera, log)
                log.info("每 %g 秒采集，内存保留 %d 张，按 Ctrl+C 停止", session.interval, camera.keep)
                try:
                    session.run(Event(), monitor.process)
                except ADBError as exc:
                    monitor.capture_failed(str(exc))
                    raise
        return 0
    except KeyboardInterrupt:
        log.info("已停止")
        return 0
    except (ADBError, OSError, ValueError) as exc:
        log.error("%s 失败，%s", args.command, exc)
        return 1
