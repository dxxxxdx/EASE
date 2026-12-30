"""EASE 基础工具入口。"""

import argparse
import sqlite3
import subprocess
import sys
from threading import Event
from pathlib import Path

from .capture import ScreenshotService
from .core.logger import get_logger
from .core.paths import DATABASE_PATH, PROJECT_DIR
from .game.csv_export import KINDS, export_csv
from .device import ADBClient


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EASE 手机连接与截图工具。无参数时启动 Tk 管理台。")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("collector", help="启动无桌面采集进程，由 systemd 托管")
    commands.add_parser("gui", help="仅运行管理台，连接已有采集服务")
    commands.add_parser("devices", help="列出设备及授权状态")
    for name, help_text in [("connect", "检查 USB 连接"), ("screenshot", "持续采集首台可用设备，断开后自动重连")]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument("-s", "--serial", help="多设备时指定 ADB 序列号")
        if name == "screenshot":
            command.add_argument("--once", action="store_true", help="手动截一张并保存 PNG")
    export = commands.add_parser("export", help="导出 SQLite 中的全部或指定类别的播报")
    export.add_argument("output", type=Path, help="目标 .csv 文件，已有文件不会被覆盖")
    export.add_argument("--kind", choices=KINDS, default="all",
                        help="all 全部（默认），eggs 刷蛋记录，notices 区域公告")
    analyze = commands.add_parser("analyze", help="只读识别本地截图，不记录统计或触发回调")
    analyze.add_argument("images", nargs="+", type=Path)
    return parser


def main() -> int:
    if len(sys.argv) == 1:
        return subprocess.call(["bash", str(PROJECT_DIR / "start.sh")])

    args = build_parser().parse_args()
    if args.command == "gui":
        from .ui.dashboard import launch
        return launch()
    if args.command == "collector":
        from .daemon.server import run
        try:
            return run()
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.command == "export":
        try:
            count = export_csv(DATABASE_PATH, args.output, kind=args.kind)
        except (OSError, sqlite3.Error, ValueError) as exc:
            print(f"导出失败，{exc}", file=sys.stderr)
            return 1
        print(f"已导出 {count} 条记录至 {args.output}")
        return 0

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

        if args.command == "screenshot" and not args.once:
            from .game.live import run_live
            from .game.store import EggStore
            from .daemon.ipc import endpoint, single_collector
            with single_collector(endpoint()):
                run_live(adb, EggStore(), log, Event(), serial=args.serial)
            return 0

        device = adb.connect(args.serial)
        log.info("已连接设备 %s", device.serial)
        if args.command == "screenshot":
            from .game.monitor import GameMonitor
            from .game.store import EggStore
            monitor = GameMonitor(device.serial, EggStore(), log)
            path = ScreenshotService(device).save()
            log.info("截图已保存到 %s", path)
            log.info("%s", monitor.process(path).message)
        return 0
    except KeyboardInterrupt:
        log.info("已停止")
        return 0
    except (RuntimeError, OSError, ValueError) as exc:
        log.error("%s 失败，%s", args.command, exc)
        return 1
