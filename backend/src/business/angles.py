import re
from math import cos, sin, tau


def cycle(value, period):
    radians = tau * value / period
    return sin(radians), cos(radians)


def signed_delta(origin, destination):
    return (destination - origin + 180) % 360 - 180


SHIFTS = ("A", "B")
# 班次标记是独立字母 A/B：不与其它字母相邻，允许编号如 YC-A001、A-001、001-A。
SHIFT_MARK = re.compile(r"(?<![A-Za-z])[AB](?![A-Za-z])", re.IGNORECASE)


def shift_label(sample_id):
    """读数按班次编号，早班 A、午后 B。

    返回 None 表示编号没有班次标记；同时出现 A 与 B 视为无法判定。
    """
    hits = {match.group(0).upper() for match in SHIFT_MARK.finditer(sample_id.strip())}
    return hits.pop() if len(hits) == 1 else None


def features(point, periodic):
    if periodic:
        return (*cycle(point.minute, 1440), *cycle(point.azimuth, 360), point.pitch)
    return point.minute, point.azimuth, point.pitch


def display_azimuth(angle):
    return round(angle % 360, 3) % 360


def clock_label(minute):
    hours, minutes = divmod(minute, 60)
    return f"{hours:02d}:{minutes:02d}"
