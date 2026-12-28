"""过滤诊断。每条一行 JSON，单独轮转，不保存截图。"""

import json
import logging
from collections import OrderedDict
from datetime import datetime
from logging.handlers import RotatingFileHandler

from .paths import LOG_DIR
from ease.vision import Box, MIN_CONFIDENCE


def get_filter_logger() -> logging.Logger:
    log = logging.getLogger("ease.filtered")
    log.propagate = False
    if not log.handlers:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            LOG_DIR / "filtered.log", maxBytes=5 * 1024 * 1024,
            backupCount=3, encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    return log


class FilterLog:
    def __init__(self, device: str, logger: logging.Logger, window: int):
        self.device = device
        self.logger = logger
        self.window = window
        self._seen = OrderedDict()

    def write(self, when: datetime, reason: str, text: str, size: tuple[int, int],
              score: float | None = None, box: Box | None = None, *,
              level=logging.INFO, key=None):
        identity = (reason, text if key is None else key)
        now = when.timestamp()
        previous = self._seen.get(identity)
        if previous is not None and 0 <= now - previous < self.window:
            return
        self._seen[identity] = now
        self._seen.move_to_end(identity)
        if len(self._seen) > 1024:
            self._seen.popitem(last=False)
        record = {
            "time": when.isoformat(timespec="milliseconds"),
            "level": logging.getLevelName(level), "device": self.device,
            "reason": reason, "text": text,
            "score": round(score, 5) if score is not None else None,
            "threshold": MIN_CONFIDENCE, "bbox": box, "size": size,
        }
        self.logger.log(level, json.dumps(record, ensure_ascii=False, separators=(",", ":")))
