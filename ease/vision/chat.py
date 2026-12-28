"""将同一行的 OCR 片段合并，区分刷新、区域公告和未通过的文字。"""

import re
from dataclasses import dataclass, replace
from math import ceil, floor

import numpy as np

from . import Box, MIN_CONFIDENCE

# 左侧的降临消息作为独立区域公告。识别形近字时保留 OCR 原文。
_NOTICE = re.compile(r"(?:天使守卫苏醒[，,]?)?圣光蛋已[降阶]临光暗区[域城][!！。]?")
_SPAWN = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9·]{1,14})刷出了"
    r"(普通|精良|稀有|史诗|传说|神话|宇宙|绝密|永恒|神圣)(?:级)?蛋[!！。]?"
)


@dataclass(frozen=True, slots=True)
class Announcement:
    egg: str
    region: str
    text: str
    confidence: float
    box: Box | None = None
    is_notice: bool = False


def parse_line(text: str, score: float, marked: bool) -> Announcement | None:
    if not marked or score < MIN_CONFIDENCE:
        return None
    line = re.sub(r"\s+", "", text).lstrip("★☆*»›>·◆◇")
    match = _SPAWN.fullmatch(line)
    if not match:
        return None
    zone, tier = match.groups()
    # 实机像素字体的常见识别混淆。
    if zone == "胡挑夹子王国":
        zone = "胡桃夹子王国"
    return Announcement(tier + "蛋", zone, text, score)


@dataclass(frozen=True, slots=True)
class RejectedLine:
    reason: str
    text: str
    confidence: float
    box: Box


def _segments(rows):
    """同一高度可能还有场景标签。只合并水平相邻或重叠的框。"""
    # 统一到 2480×1116 后，一个聊天汉字约 32 像素，允许两个字宽的空隙。
    max_gap = 64
    for row in rows:
        group = []
        right = 0
        for part in sorted(row, key=lambda p: p[1]):
            left = part[1]
            if group and left > right + max_gap:
                yield group
                group = []
            group.append(part)
            right = max(right, max(point[0] for point in part[4]))
        if group:
            yield group


def read_lines(image, boxes, rejected: list[RejectedLine] | None = None) -> list[Announcement]:
    parts = []
    for quad, text, score in (() if boxes is None else boxes):
        x = min(pt[0] for pt in quad)
        y = sum(pt[1] for pt in quad) / len(quad)
        parts.append((y, x, text, score, quad))
    rows = []
    for part in sorted(parts, key=lambda item: item[:2]):
        if not rows or part[0] - rows[-1][0][0] > 15:
            rows.append([])
        rows[-1].append(part)

    found = []
    for row in _segments(rows):
        y, x = row[0][:2]
        text = "".join(p[2] for p in row)
        score = min(float(p[3]) for p in row)
        points = [point for part in row for point in part[4]]
        xs, ys = zip(*points)
        box = Box(floor(min(xs)), floor(min(ys)), ceil(max(xs)), ceil(max(ys)))
        if x > 85 or y < 70:
            reason = "非聊天行位置"
        elif score < MIN_CONFIDENCE:
            reason = "文字置信度不足"
        elif _NOTICE.fullmatch(re.sub(r"\s+", "", text)):
            found.append(Announcement("圣光蛋", "光暗区域", text, score, box, True))
            continue
        else:
            # 彩色星号和限定的句式共同过滤普通聊天。
            patch = image[int(y)-14:int(y)+14, :38]
            colored = (np.ptp(patch, axis=2) > 85) & (patch.max(axis=2) > 205)
            marked = np.count_nonzero(colored) >= 15
            announcement = parse_line(text, score, marked)
            if announcement:
                found.append(replace(announcement, box=box))
                continue
            reason = "不符合刷新句式" if marked else "缺少彩色星号"
        if rejected is not None:
            rejected.append(RejectedLine(reason, text, score, box))
    return found
