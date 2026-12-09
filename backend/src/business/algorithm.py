from .angles import features
from .calibration import fit, usable
from .observations import MIN_EVIDENCE, split_observations
from .stencil import correction_row

SHIFT_TITLE = {"A": "早班 A", "B": "午后 B"}


def _predict(model, points):
    if model is None:
        return [0.0] * len(points)
    return [float(value) for value in model.predict([features(point, periodic=True) for point in points])]


def _reason(cal, hold, holdout_error, tolerance):
    """说明某班次为何不能据其留出误差放样；可用时返回 None。"""
    if not cal:
        return "该班次没有可用标定读数"
    if len(hold) < MIN_EVIDENCE:
        return f"该班次可用留出复测不足 {MIN_EVIDENCE} 条"
    if holdout_error is None:
        return "该班次没有可用留出复测"
    if holdout_error > tolerance:
        return f"该班次留出 MAE {holdout_error:.3f}° 超过返校阈值 {tolerance}°"
    return None


def analyze(rows, parameter):
    calibration, holdout, candidates = split_observations(rows)
    output = []
    metrics = []
    blocked = []
    for shift in sorted(candidates):
        cal = usable(calibration.get(shift, []))
        hold = usable(holdout.get(shift, []))
        points = candidates[shift]
        baseline_error = None
        periodic_error = None
        model = None
        # 每个班次只用自己的标定点拟合、只用自己的留出点报告误差。
        if cal:
            try:
                # 参考角偏离超限的读数已在 usable() 中剔除；若仍有离群点，宁可
                # 让该班返校，也不静默丢掉整班待放样点。
                _, baseline_error = fit(cal, hold, periodic=False)
                model, periodic_error = fit(cal, hold, periodic=True)
            except ValueError:
                model = None
        reason = _reason(cal, hold, periodic_error, parameter)
        trusted = reason is None
        predictions = _predict(model, points)
        for point, prediction in zip(points, predictions):
            output.append(correction_row(point, prediction, parameter, trusted=trusted))
        title = SHIFT_TITLE.get(shift, f"未标注班次{shift}".strip())
        metrics.extend([
            {"label": f"{title} 可用标定点", "value": len(cal)},
            {"label": f"{title} 可用留出复测点", "value": len(hold)},
            {"label": f"{title} 原始分钟与方位角留出 MAE（°）",
             "value": round(baseline_error, 4) if baseline_error is not None else None},
            {"label": f"{title} 周期特征留出 MAE（°）",
             "value": round(periodic_error, 4) if periodic_error is not None else None},
        ])
        if not trusted:
            blocked.append(f"{title}：{reason}，{len(points)} 条待放样点先返校")
    metrics.append({"label": "跨正北待放样点", "value": sum(row["crosses_north"] for row in output)})
    output.sort(key=lambda row: (-abs(row["correction_deg"]), row["sample_id"]))
    rechecks = sum(row["decision"] == "转台返校" for row in output)
    notes = [
        "模拟时钟对应馆内投影灯顺序，整圈标定使用人工光源。",
        "同一夹具的角度校订可复用。更换灯臂或基座后需重新标定。",
        "两班读数分别校订，并按各班自己的留出误差判断能否放样。",
    ]
    notes.extend(blocked)
    return {
        "summary": f"{len(output)} 条待放样影线，{rechecks} 条返校。",
        "rows": output,
        "metrics": metrics,
        "notes": notes,
    }
