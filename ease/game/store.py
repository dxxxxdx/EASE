"""本地播报记录。区域公告与刷新统计分开查询。"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from ease.core.paths import DATABASE_PATH
from ease.vision import Box
from .events import EggEvent


class EggReader:
    """管理台只查询已有历史，创建表和迁移均由采集端负责。"""

    def __init__(self, path: Path = DATABASE_PATH):
        self.path = path

    def _read(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def totals(self) -> dict[str, int]:
        if not self.path.exists():
            return {}
        with closing(self._read()) as db:
            return dict(db.execute("SELECT egg, count(*) FROM egg_events WHERE is_notice=0 GROUP BY egg"))

    def recent(self, limit=300, *, notices=False):
        if not self.path.exists():
            return []
        with closing(self._read()) as db:
            rows = db.execute("""
                SELECT first_seen, egg, region, confidence, raw_text, device, x1,y1,x2,y2,width,height
                FROM egg_events WHERE is_notice=? ORDER BY first_seen DESC, id DESC LIMIT ?
            """, (notices, limit))
            return [
                (datetime.fromtimestamp(t).strftime("%F %T"), egg, region, f"{score:.1%}",
                 str(Box(x1, y1, x2, y2)) if x1 is not None else "—",
                 f"{w} × {h}" if w else "—", text, device)
                for t, egg, region, score, text, device, x1, y1, x2, y2, w, h in rows
            ]


class EggStore(EggReader):
    MERGE_SECONDS = 5 * 60

    def __init__(self, path: Path = DATABASE_PATH):
        super().__init__(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS egg_events (
                    id INTEGER PRIMARY KEY,
                    first_seen REAL NOT NULL, last_seen REAL NOT NULL,
                    device TEXT NOT NULL, region TEXT NOT NULL, egg TEXT NOT NULL,
                    raw_text TEXT NOT NULL, confidence REAL NOT NULL, frame TEXT NOT NULL
                )""")
            # 旧版已有的刷新记录保留。只有能匹配到原始帧时才补录坐标。
            db.execute("BEGIN IMMEDIATE")
            existing = {row[1] for row in db.execute("PRAGMA table_info(egg_events)")}
            for column in ("is_notice", "x1", "y1", "x2", "y2", "width", "height"):
                if column not in existing:
                    default = " NOT NULL DEFAULT 0" if column == "is_notice" else ""
                    db.execute(f"ALTER TABLE egg_events ADD COLUMN {column} INTEGER{default}")
            db.execute("""CREATE INDEX IF NOT EXISTS egg_first
                          ON egg_events(device, region, egg, first_seen)""")
            db.execute("CREATE INDEX IF NOT EXISTS egg_time ON egg_events(first_seen)")

    def record(self, event: EggEvent) -> bool:
        return self.record_frame([event])[0]

    def record_frame(self, events: list[EggEvent]) -> list[bool]:
        """一次提交一帧，按输入顺序返回各条播报是否新增。"""
        added = [False] * len(events)
        if not events:
            return added
        groups = {}
        for i, event in enumerate(events):
            key = (event.device, event.region, event.egg, event.is_notice)
            # 同一帧同一文字框只取一次。区域公告仍按原规则合并。
            box = None if event.is_notice else event.box
            groups.setdefault(key, {}).setdefault(box, i)

        t = events[0].time.timestamp()
        frame = events[0].screenshot.name if events[0].screenshot else ""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for key, rows in groups.items():
                if len(rows) > 1:
                    rows.pop(None, None)  # 无坐标时无法证明是另一行
                previous = db.execute("""
                    SELECT id, frame, x1 FROM egg_events
                    WHERE device=? AND region=? AND egg=? AND is_notice=?
                        AND first_seen < ? AND first_seen > ?
                    ORDER BY first_seen DESC, id DESC
                """, (*key, t + self.MERGE_SECONDS, t - self.MERGE_SECONDS)).fetchall()

                # 聊天会上滚，跨帧只比较条数。每条旧记录最多抵消当前帧的一行。
                for rank, i in enumerate(rows.values()):
                    event = events[i]
                    if rank < len(previous):
                        old_id, old_frame, old_x = previous[rank]
                        if frame and old_frame == frame and old_x is None and event.box:
                            db.execute("""UPDATE egg_events SET x1=?,y1=?,x2=?,y2=?,width=?,height=?
                                          WHERE id=?""", (*event.box, *event.size, old_id))
                        continue
                    box = event.box or (None,) * 4
                    db.execute("""
                        INSERT INTO egg_events
                            (first_seen,last_seen,device,region,egg,is_notice,raw_text,confidence,frame,
                             x1,y1,x2,y2,width,height)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, (t, t, *key, event.text, event.confidence, frame, *box, *event.size))
                    added[i] = True
        return added
