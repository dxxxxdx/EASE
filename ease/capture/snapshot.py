"""保存点击时冻结的预览缓存，不调用 ADB，不参与单张截图的轮转。"""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .frame import Frame


def save_snapshot(frames: list[Frame], directory: Path) -> Path:
    """接收从新到旧的帧，整组写完后发布一个独立目录。"""
    if not frames:
        raise ValueError("还没有可保存的截图")
    parent = directory / "snapshots"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent, prefix=".saving-") as tmp:
        batch = Path(tmp) / "frames"
        batch.mkdir(mode=0o700)
        for frame in reversed(frames[:5]):
            # 与单张截图使用相同的文件名格式，离线回放可从中读取原采集时间。
            with (batch / frame.time.strftime("%Y%m%d_%H%M%S_%f.png")).open("xb") as f:
                f.write(frame.png)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = parent / f"{stamp}_{Path(tmp).name.removeprefix('.saving-')}"
        batch.rename(target)
        return target
