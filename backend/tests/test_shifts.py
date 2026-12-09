import math
from random import Random

import pytest

from src.business.algorithm import analyze
from src.business.angles import shift_label
from src.business.demo import demo_rows
from src.business.observations import MIN_EVIDENCE, split_observations


def _point(rng, sample_id, shift, split, index):
    minute = (index * 1440 // 200 + rng.randrange(7)) % 1440
    azimuth = round(rng.uniform(0, 360), 2)
    pitch = rng.choice([-4, -2, 0, 2, 4])
    if split == "待放样":
        reference = None
    else:
        delta = (
            -1.6 + 2.9 * math.cos(math.tau * minute / 1440)
            + 1.1 * math.sin(math.tau * minute / 1440)
            + 1.5 * math.sin(math.tau * azimuth / 360) + 0.25 * pitch + rng.gauss(0, 0.09)
        )
        reference = round((azimuth + delta) % 360, 3) % 360
    return {
        "sample_id": f"{sample_id}-{shift}", "split": split, "minute": minute,
        "azimuth_deg": azimuth, "pitch_deg": pitch, "reference_deg": reference,
    }


def batch(shift, calibration, holdout, pending=3, seed=1):
    rng = Random(seed)
    rows = []
    for split, prefix, count in (("标定", "C", calibration), ("留出", "H", holdout), ("待放样", "P", pending)):
        for index in range(count):
            rows.append(_point(rng, f"{prefix}{index:03}", shift, split, index))
    return rows


@pytest.mark.parametrize("sample_id, expected", [
    ("YC-P01-A", "A"), ("YC-P01-B", "B"), ("A-001", "A"), ("001-A", "A"),
    ("YC-A001", "A"), ("YC-B-02", "B"), ("yc-p01-a", "A"),
])
def test_shift_label_detected(sample_id, expected):
    assert shift_label(sample_id) == expected


@pytest.mark.parametrize("sample_id", ["YC-001", "YC-C001", "YC-AB001", "YZ-P01"])
def test_shift_label_missing_or_ambiguous(sample_id):
    assert shift_label(sample_id) is None


def test_demo_batches_are_320_and_40():
    rows = demo_rows()
    assert sum(row["sample_id"].endswith("-A") for row in rows) == 320
    assert sum(row["sample_id"].endswith("-B") for row in rows) == 40


def test_demo_afternoon_shift_goes_back_for_recheck():
    result = analyze(demo_rows(), 2.5)
    rows = {row["sample_id"]: row for row in result["rows"]}
    assert rows["YC-P01-A"]["decision"] == "按角放样"
    assert rows["YC-P01-A"]["crosses_north"] is True
    assert 0.4 <= rows["YC-P02-A"]["corrected_deg"] <= 1.8
    assert rows["YC-P03-A"]["decision"] == "转台返校"
    for sample in ("YC-P04-B", "YC-P05-B", "YC-P06-B"):
        assert rows[sample]["decision"] == "转台返校"
    assert any("午后 B" in note and "12" in note for note in result["notes"])


def test_each_shift_uses_its_own_holdout_evidence():
    rows = batch("A", 60, 20, seed=11) + batch("B", 60, 5, seed=12)
    result = analyze(rows, 2.5)
    decisions = {(row["sample_id"][-1], row["decision"]) for row in result["rows"]}
    assert ("A", "按角放样") in decisions
    assert all(decision == "转台返校" for shift, decision in decisions if shift == "B")


def test_small_shift_cannot_borrow_large_shift_evidence():
    # 午后 B 只有 40 条且留出不足 12 条；早班 A 证据充足也不能让 B 放样。
    rows = batch("A", 120, 30, seed=21) + batch("B", 30, 4, seed=22)
    result = analyze(rows, 2.5)
    b_rows = [row for row in result["rows"] if row["shift"] == "B"]
    assert b_rows and all(row["decision"] == "转台返校" for row in b_rows)


def test_high_holdout_error_blocks_shift():
    rng = Random(31)
    rows = batch("A", 80, 20, seed=31)
    for row in rows:
        if row["split"] == "留出":
            row["reference_deg"] = (row["reference_deg"] + 6) % 360
    result = analyze(rows, 2.5)
    assert all(row["decision"] == "转台返校" for row in result["rows"])
    assert any("MAE" in note for note in result["notes"])


def test_unmarked_legacy_batch_treated_as_early_shift():
    rows = [{**row, "sample_id": row["sample_id"].replace("-A", "")} for row in batch("A", 60, 20, seed=41)]
    result = analyze(rows, 2.5)
    assert all(row["shift"] == "A" for row in result["rows"])


def test_partially_marked_batch_is_rejected():
    rows = batch("A", 60, 20, seed=51)
    rows[0]["sample_id"] = rows[0]["sample_id"].replace("-A", "")
    with pytest.raises(ValueError, match="未标注班次"):
        split_observations(rows)


def test_missing_evidence_threshold_is_twelve():
    rows = batch("A", 60, MIN_EVIDENCE, seed=61)
    result = analyze(rows, 2.5)
    assert any(row["decision"] == "按角放样" for row in result["rows"])
    fewer = batch("A", 60, MIN_EVIDENCE - 1, seed=62)
    result = analyze(fewer, 2.5)
    assert all(row["decision"] == "转台返校" for row in result["rows"])
