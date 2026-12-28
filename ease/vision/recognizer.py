"""红魔横屏布局。回家模板来自实机画面，文字识别在本机 CPU 上运行。"""

from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

from ease.capture import Frame
from . import MIN_CONFIDENCE, REFERENCE, Box
from .chat import Announcement, RejectedLine, read_lines


def _create_ocr():
    try:
        from rapidocr import RapidOCR
    except ModuleNotFoundError as exc:
        if exc.name != "rapidocr":
            raise
        # 保留已安装旧版引擎的开发环境。新部署统一使用 requirements.txt。
        from rapidocr_onnxruntime import RapidOCR as LegacyOCR
        return LegacyOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    return RapidOCR(params={
        "Global.log_level": "warning",
        "Global.use_cls": False,
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    })


def _ocr_lines(output):
    """统一为 (四边形, 文本, 分数)，避免对 NumPy 数组直接判断真值。"""
    if isinstance(output, tuple):
        rows, _ = output
        return () if rows is None else rows
    if output.boxes is None or len(output.boxes) == 0:
        return ()
    return zip(output.boxes, output.txts, output.scores, strict=True)


@dataclass(frozen=True, slots=True)
class Reading:
    home_score: float
    announcements: tuple[Announcement, ...] = ()
    ocr_error: str = ""
    size: tuple[int, int] = REFERENCE
    home_box: Box | None = None
    rejected: tuple[RejectedLine, ...] = ()

    @property
    def online(self):
        return self.home_score >= MIN_CONFIDENCE


class Recognizer:
    def __init__(self):
        with np.load(Path(__file__).with_name("home.npz")) as assets:
            self.template = assets["template"]
        self._ocr = None
        self._last_chat = None
        self._last_result = ((), ())

    def _home_match(self, frame) -> tuple[float, Box | None]:
        roi = cv2.cvtColor(frame[:215, 810:1630], cv2.COLOR_BGR2GRAY)
        scores = cv2.matchTemplate(roi, self.template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        h, w = self.template.shape
        # 匹配系数对亮度不敏感，补查文字亮度以排除灰暗的菜单遮罩。
        if roi[y:y+h, x:x+w].max() < 190:
            return 0.0, None
        return score, Box(810 + x, y, 810 + x + w, y + h)

    def _read_chat(self, chat):
        if self._last_chat is not None and np.array_equal(chat, self._last_chat):
            return self._last_result
        if self._ocr is None:
            self._ocr = _create_ocr()
        # 由 EASE 统一应用 75% 门槛，低分候选也能进入诊断日志。
        output = self._ocr(chat.copy(), use_cls=False, text_score=0.0)
        boxes = _ocr_lines(output)
        rejected = []
        accepted = read_lines(chat, boxes, rejected)
        result = (tuple(accepted), tuple(rejected))
        self._last_chat = chat.copy()
        self._last_result = result
        return result

    def read(self, source: Frame | Path) -> Reading:
        if isinstance(source, Frame):
            image = cv2.imdecode(np.frombuffer(source.png, np.uint8), cv2.IMREAD_COLOR)
        else:
            image = cv2.imread(str(source), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("无法解码截图")
        size = image.shape[1], image.shape[0]
        if size != REFERENCE:
            image = cv2.resize(image, REFERENCE, interpolation=cv2.INTER_CUBIC)
        score, home = self._home_match(image)
        result = Reading(score, size=size, home_box=home.to_original(*size) if home else None)
        if not result.online:
            return result
        try:
            # 只对左侧聊天框运行 OCR，顶部中央的横幅不进入识别区域。
            rows, rejects = self._read_chat(image[:460, :720])
            messages = tuple(replace(row, box=row.box.to_original(*size)) for row in rows)
            rejected = tuple(replace(row, box=row.box.to_original(*size)) for row in rejects)
            return replace(result, announcements=messages, rejected=rejected)
        except Exception as exc:
            return replace(result, ocr_error=str(exc))
