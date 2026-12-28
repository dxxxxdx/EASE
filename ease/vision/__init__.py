"""识别阈值和原图坐标。"""

from math import ceil, floor
from typing import NamedTuple

MIN_CONFIDENCE = 0.75
REFERENCE = (2480, 1116)


class Box(NamedTuple):
    """以原图左上角为原点，右侧和下侧边界不包含在框内。"""
    left: int
    top: int
    right: int
    bottom: int

    def to_original(self, width: int, height: int):
        w, h = REFERENCE
        return Box(max(0, floor(self.left * width / w)), max(0, floor(self.top * height / h)),
                   min(width, ceil(self.right * width / w)), min(height, ceil(self.bottom * height / h)))

    def __str__(self):
        return f"({self.left},{self.top})–({self.right},{self.bottom})"
