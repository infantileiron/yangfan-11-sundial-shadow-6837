from math import cos, sin, tau
from random import Random


def _row(sample_id, split, minute, azimuth, pitch, reference):
    return {
        "sample_id": sample_id, "split": split, "minute": minute, "azimuth_deg": azimuth,
        "pitch_deg": pitch, "reference_deg": reference,
    }


def _fixture_rows(shift, seed, calibration, holdout):
    """每班次一套独立的标定/留出读数；两班测的是同一批工位，但各自成批。"""
    rng = Random(seed)
    rows = []
    for split, prefix, points in (("标定", "C", calibration), ("留出", "H", holdout)):
        for index in range(points):
            minute = (index * 1440 // points + rng.randrange(1440 // points)) % 1440
            azimuth = round(rng.randrange(36000) / 100, 2)
            pitch = rng.choice([-4, -2, 0, 2, 4])
            delta = (
                -1.6 + 2.9 * cos(tau * minute / 1440) + 1.1 * sin(tau * minute / 1440)
                + 1.5 * sin(tau * azimuth / 360) + 0.25 * pitch + rng.gauss(0, 0.09)
            )
            reference = round((azimuth + delta) % 360, 3) % 360
            rows.append(_row(f"YC-{prefix}{index + 1:03}-{shift}", split, minute, azimuth, pitch, reference))
    return rows


def demo_rows():
    # 早班 A 交来 320 条（269 标定、48 留出、3 待放样）,
    # 午后 B 只有 40 条（30 标定、7 留出、3 待放样）；B 的可用留出复测不足 12 条，
    # 因此 B 的待放样点会先返校，而不是跟着 A 的证据一起放样。
    rows = _fixture_rows("A", 52111, 269, 48)
    rows += _fixture_rows("B", 52113, 30, 7)
    pending = [
        ("A", 1, 1439, 359.8, 0),
        ("A", 2, 1, 359.8, 0),
        ("A", 3, 720, 180, -4),
        ("B", 4, 360, 85, 2),
        ("B", 5, 1010, 245, 1),
        ("B", 6, 1110, 268, -1),
    ]
    for shift, index, minute, azimuth, pitch in pending:
        rows.append(_row(f"YC-P{index:02}-{shift}", "待放样", minute, azimuth, pitch, None))
    return rows


def sample(sample_id, split, minute, azimuth, pitch, reference):
    return _row(sample_id, split, minute, azimuth, pitch, reference)
