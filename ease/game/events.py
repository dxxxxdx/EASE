"""业务事件。时间采用采集机的本地时区，和 OCR 执行时间无关。"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from ease.vision import Box, REFERENCE


@dataclass(frozen=True, slots=True)
class EggEvent:
    time: datetime
    egg: str
    region: str
    text: str
    confidence: float
    device: str
    screenshot: Path | None
    box: Box | None = None
    size: tuple[int, int] = REFERENCE
    is_notice: bool = False


@dataclass(frozen=True, slots=True)
class DisconnectEvent:
    time: datetime
    device: str
    reason: Literal["home_missing", "capture_failed"]
    detail: str
    screenshot: Path | None
