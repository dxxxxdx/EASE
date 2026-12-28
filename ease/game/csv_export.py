"""从本机 SQLite 只读导出播报，供管理台和命令行共用。"""

import csv
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

KINDS = {"all": "全部记录", "eggs": "刷蛋记录", "notices": "区域公告"}
_HEADER = ("记录ID", "首次采集时间", "最后采集时间", "类型", "区域", "蛋种", "置信度",
           "左上X", "左上Y", "右下X", "右下Y", "原图宽度", "原图高度", "识别原文", "设备", "截图文件")


def _text(value: str) -> str:
    # 电子表格打开外部文字时避免把它解释为公式。
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def _time(timestamp):
    return datetime.fromtimestamp(timestamp).isoformat(sep=" ", timespec="microseconds")


def export_csv(database: Path, target: Path, *, kind="all", overwrite=False) -> int:
    """按采集时间从早到晚导出完整类别，返回记录数，空表也写入表头。"""
    if kind not in KINDS:
        raise ValueError("未知的记录类型")
    if target.suffix.lower() != ".csv" or target.resolve() == database.resolve():
        raise ValueError("保存文件名必须以 .csv 结尾，不能覆盖数据库")
    if not database.is_file():
        raise FileNotFoundError(f"找不到播报数据库 {database}")
    if target.exists() and not overwrite:
        raise FileExistsError(f"文件已存在，请换一个文件名 {target}")

    sql = """SELECT id, first_seen, last_seen, is_notice, region, egg, confidence,
                    x1, y1, x2, y2, width, height, raw_text, device, frame
             FROM egg_events"""
    params = ()
    if kind != "all":
        sql += " WHERE is_notice=?"
        params = (int(kind == "notices"),)
    sql += " ORDER BY first_seen, id"

    # 单次查询保证采集过程中导出的行属于同一快照。写完后再发布文件。
    tmp = NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", delete=False,
                             dir=target.parent, prefix=".ease-", suffix=".tmp")
    partial = Path(tmp.name)
    count = 0
    try:
        uri = database.resolve().as_uri() + "?mode=ro"
        with tmp, closing(sqlite3.connect(uri, uri=True)) as db:
            writer = csv.writer(tmp)
            writer.writerow(_HEADER)
            for row in db.execute(sql, params):
                ident, first, last, notice, region, egg, score, *coords, text, device, frame = row
                writer.writerow((ident, _time(first), _time(last), "区域公告" if notice else "刷新",
                                 _text(region), _text(egg), f"{score:.5%}", *coords,
                                 _text(text), _text(device), _text(frame)))
                count += 1
        if overwrite:
            partial.replace(target)
        else:
            target.hardlink_to(partial)  # 目标在导出期间被创建时也不会覆盖它
    finally:
        partial.unlink(missing_ok=True)
    return count
