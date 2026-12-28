"""本地截图目录。只管理 EASE 生成的时间戳文件。"""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from ease.core.paths import SCREENSHOT_DIR

DEFAULT_KEEP = 5
_NAME = re.compile(r"[0-9]{8}_[0-9]{6}_[0-9]{6}\.png")


@dataclass(frozen=True, slots=True)
class ScreenshotHistory:
    directory: Path = SCREENSHOT_DIR

    def recent(self) -> list[Path]:
        if not self.directory.exists():
            return []
        return sorted(
            (p for p in self.directory.iterdir()
             if _NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()),
            reverse=True,
        )

    def store(self, data: bytes, keep: int = DEFAULT_KEEP) -> Path:
        if keep < 1:
            raise ValueError("至少保留一张截图")
        self.directory.mkdir(parents=True, exist_ok=True)
        # 写完才发布，读者不会看到半张 PNG。写入失败时不清除历史。
        with NamedTemporaryFile(dir=self.directory, delete_on_close=False) as tmp:
            tmp.write(data)
            tmp.close()
            path = self.directory / f"{datetime.now():%Y%m%d_%H%M%S_%f}.png"
            Path(tmp.name).replace(path)

        for old in self.recent()[keep:]:
            old.unlink(missing_ok=True)
        return path
