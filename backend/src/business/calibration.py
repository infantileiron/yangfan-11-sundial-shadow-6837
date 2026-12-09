from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .angles import features, signed_delta

# 参考角与刻度角偏离的物理上限；超过即说明坐标口径或灯臂安装有误，该读数不可用。
MAX_DEVIATION = 25


def targets(points):
    return [signed_delta(point.azimuth, point.reference) for point in points]


def usable(points):
    """剔除参考角偏离超过物理上限的读数；这些读数不足以作为证据。"""
    return [point for point in points if abs(signed_delta(point.azimuth, point.reference)) <= MAX_DEVIATION]


def fit(calibration, holdout, periodic):
    """在单一班次的标定点上拟合；留出点只用于报告独立误差，不参与训练。"""
    if not calibration:
        raise ValueError("该班次没有可用标定点，无法拟合修正模型。")
    model = make_pipeline(StandardScaler(), Ridge(alpha=0.35))
    model.fit([features(point, periodic) for point in calibration], targets(calibration))
    if not holdout:
        return model, None
    predictions = model.predict([features(point, periodic) for point in holdout])
    return model, float(mean_absolute_error(targets(holdout), predictions))
