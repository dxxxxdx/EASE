import csv
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from ease import cli
from ease.game.csv_export import export_csv
from ease.game.events import EggEvent
from ease.game.store import EggStore
from ease.vision import Box


class ExportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.db = self.directory / "记录 #1.db"
        self.store = EggStore(self.db)
        self.target = self.directory / "记录.csv"
        self.event = EggEvent(datetime(2026, 12, 28, 1, 54, 57, 123456), "绝密蛋",
                              "史前", '史前,"刷新"\n绝密蛋', .94721, "phone", None,
                              Box(34, 316, 474, 359))

    def rows(self):
        with self.target.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_roundtrip_and_separate_rows(self):
        self.store.record_frame([self.event, replace(self.event, box=Box(35, 372, 474, 415))])
        before = self.db.read_bytes()
        self.assertEqual(export_csv(self.db, self.target), 2)
        self.assertEqual(before, self.db.read_bytes())
        self.assertTrue(self.target.read_bytes().startswith(b"\xef\xbb\xbf"))
        a, b = self.rows()
        self.assertEqual(a["首次采集时间"], "2026-12-28 01:54:57.123456")
        self.assertEqual(a["置信度"], "94.72100%")
        self.assertEqual(a["识别原文"], self.event.text)
        self.assertEqual((a["左上Y"], b["左上Y"]), ("316", "372"))
        self.assertNotEqual(a["记录ID"], b["记录ID"])
        self.assertEqual(a["截图文件"], "")

    def test_categories_and_order(self):
        self.store.record(self.event)
        self.store.record(replace(self.event, time=datetime(2026, 12, 27), egg="圣光蛋",
                                  is_notice=True, text="=1+1", box=None))
        for kind, expected in [("all", ["区域公告", "刷新"]), ("eggs", ["刷新"]),
                               ("notices", ["区域公告"])]:
            self.assertEqual(export_csv(self.db, self.target, kind=kind, overwrite=True), len(expected))
            self.assertEqual([r["类型"] for r in self.rows()], expected)
        notice, = self.rows()
        self.assertEqual(notice["识别原文"], "'=1+1")
        self.assertEqual(notice["左上X"], "")

    def test_full_history_beyond_preview(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany("""INSERT INTO egg_events
                (first_seen,last_seen,device,region,egg,raw_text,confidence,frame)
                VALUES (?,?,'phone','史前','绝密蛋','播报',1,'')""", [(n, n) for n in range(350)])
        self.assertEqual(len(self.store.recent()), 300)
        self.assertEqual(export_csv(self.db, self.target), 350)
        self.assertEqual(len(self.rows()), 350)

    def test_empty_table_and_existing_file(self):
        self.assertEqual(export_csv(self.db, self.target), 0)
        self.assertIn("首次采集时间", self.target.read_text(encoding="utf-8-sig"))
        self.assertEqual(self.rows(), [])
        with self.assertRaises(FileExistsError):
            export_csv(self.db, self.target)
        with self.assertRaises(ValueError):
            export_csv(self.db, self.db, overwrite=True)

    def test_missing_or_broken_source_preserves_output(self):
        source = self.directory / "missing.db"
        self.target.write_bytes(b"prior")
        with self.assertRaises(FileNotFoundError):
            export_csv(source, self.target, overwrite=True)
        self.assertFalse(source.exists())
        source.write_bytes(b"invalid database")
        with self.assertRaises(sqlite3.Error):
            export_csv(source, self.target, overwrite=True)
        self.assertEqual(self.target.read_bytes(), b"prior")
        self.assertFalse(list(self.directory.glob(".ease-*.tmp")))

    def test_cli_uses_database_only(self):
        self.store.record(self.event)
        with (patch.object(cli, "DATABASE_PATH", self.db),
              patch("sys.argv", ["main.py", "export", str(self.target), "--kind", "eggs"]),
              patch.object(cli, "ADBClient") as adb, redirect_stdout(io.StringIO()),
              redirect_stderr(io.StringIO())):
            self.assertEqual(cli.main(), 0)
            self.assertEqual(cli.main(), 1)
            adb.assert_not_called()
        self.assertEqual(len(self.rows()), 1)
