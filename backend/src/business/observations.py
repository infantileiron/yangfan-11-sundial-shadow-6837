from collections import defaultdict
from dataclasses import dataclass

from .angles import SHIFTS, shift_label

# 留出复测是该班次唯一独立的判断证据：少于 12 条时不足以判断能否放样。
MIN_EVIDENCE = 12


@dataclass(frozen=True)
class ShadowPoint:
    sample_id: str
    shift: str
    minute: int
    azimuth: float
    pitch: float
    reference: float | None


def _shift_of(row):
    explicit = row.get("shift")
    if isinstance(explicit, str):
        label = explicit.strip().upper()
        if label in SHIFTS:
            return label
        if label:
            raise ValueError(f"{row['sample_id']} 的班次应为 A 或 B。")
    return shift_label(row["sample_id"])


def split_observations(rows):
    """按班次、再按测次分组；各班的标定与留出只服务本班。

    读数按班次编号：早班 A、午后 B。整批都没有班次标记的旧数据按早班处理，
    仍执行同样的留出证据规则；只标注了一部分则视为混编并报错。
    """
    labels = [_shift_of(row) for row in rows]
    if all(label is None for label in labels):
        labels = ["A"] * len(rows)
    elif any(label is None for label in labels):
        missing = next(row["sample_id"] for row, label in zip(rows, labels) if label is None)
        raise ValueError(f"{missing} 未标注班次，同一批读数须统一按班次编号（早班 A、午后 B）。")
    groups = defaultdict(lambda: defaultdict(list))
    for row, shift in zip(rows, labels):
        minute = row["minute"]
        azimuth = row["azimuth_deg"] % 360
        reference = row["reference_deg"]
        split = row["split"]
        if int(minute) != minute:
            raise ValueError(f"{row['sample_id']} 的模拟分钟须为整数。")
        if (reference is None) != (split == "待放样"):
            raise ValueError("标定与留出点必须提供参考角，待放样点必须留空。")
        point = ShadowPoint(row["sample_id"], shift, int(minute), azimuth, row["pitch_deg"], reference)
        groups[shift][split].append(point)
    calibration = {shift: splits["标定"] for shift, splits in groups.items()}
    holdout = {shift: splits["留出"] for shift, splits in groups.items()}
    candidates = {shift: splits["待放样"] for shift, splits in groups.items() if splits["待放样"]}
    if not candidates:
        raise ValueError("至少需要 1 个待放样点。")
    return calibration, holdout, candidates
