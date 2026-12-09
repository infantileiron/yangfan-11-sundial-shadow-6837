import json
import logging
import math
from datetime import timedelta

from sqlalchemy import and_, select, update

from src.business.algorithm import analyze
from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session
from src.constants.workflow import Stage
from src.models.base import new_id, utcnow
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.services.audit import record
from src.services.exports import result_keys
from src.utils.csv_data import render_csv

log = logging.getLogger(__name__)
LEASE = timedelta(minutes=10)


def _signed(db, run_id):
    return db.scalar(select(Review.id).where(Review.run_id == run_id)) is not None


def _has_result(run):
    return run.result is not None and run.artifact is not None


def claim():
    expired = utcnow() - LEASE
    stale = and_(Run.status == Stage.RUNNING.value, Run.started_at < expired)
    with Session.begin() as db:
        # 被中断的租约放回队列，由同一张单重跑；已签发或已有结果的单不再重算。
        for run in db.scalars(select(Run).where(stale).with_for_update(skip_locked=True)):
            run.lease = None
            run.started_at = None
            if _signed(db, run.id) or _has_result(run):
                run.status = Stage.SUCCEEDED.value
                record(db, "worker", "run_preserved", run.id)
            else:
                run.status = Stage.QUEUED.value
                record(db, "worker", "run_requeued", run.id)
        run = db.scalar(
            select(Run).where(Run.status == Stage.QUEUED.value)
            .order_by(Run.created_at, Run.id).limit(1).with_for_update(skip_locked=True)
        )
        if run is None:
            return None
        run.status = Stage.RUNNING.value
        run.lease = new_id()
        run.started_at = utcnow()
        run.attempts += 1
        dataset = db.get(Dataset, run.dataset_id)
        return run.id, run.lease, run.parameter, dataset.rows


def verify_result(result):
    if not result["rows"]:
        raise ValueError("当前参数没有得到可交接的结果。请检查数据并调整参数。")
    samples = set()
    chart = PROFILE["chart"]["key"]
    for row in result["rows"]:
        if not set(result_keys()).issubset(row) or row["sample_id"] in samples:
            raise ValueError("算法结果包含重复样本或缺少导出列。")
        if not isinstance(row[chart], (float, int)) or not math.isfinite(row[chart]):
            raise ValueError("算法结果包含无效的图表数值。")
        samples.add(row["sample_id"])
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    return result


def execute(job):
    run_id, lease, parameter, rows = job
    artifact = None
    result = None
    error = None
    try:
        result = verify_result(analyze(rows, parameter))
        artifact = f"{run_id}-{lease}.csv"
        path = ARTIFACTS / artifact
        temporary = path.with_suffix(".tmp")
        temporary.write_text("\ufeff" + render_csv(result["rows"], result_keys(), protect=True), encoding="utf-8")
        temporary.replace(path)
    except ValueError as exc:
        error = str(exc)
    except Exception:
        log.exception("Run %s failed", run_id)
        error = "计算或导出失败。请检查输入并重新提交。"
    if error:
        result = None
    stage = Stage.FAILED.value if error else Stage.SUCCEEDED.value
    keep = False
    previous = None
    with Session.begin() as db:
        signed = db.scalar(select(Review.id).where(Review.run_id == run_id))
        if signed is None:
            run = db.get(Run, run_id)
            previous = run.artifact if run is not None else None
            change = db.execute(update(Run).where(Run.id == run_id, Run.lease == lease, Run.status == Stage.RUNNING.value).values(
                status=stage, result=result, artifact=artifact if not error else None, error=error, finished_at=utcnow(),
            ))
            keep = bool(change.rowcount)
            if keep:
                record(db, "worker", f"run_{stage}", run_id)
    if artifact and (error or not keep):
        # 已签发交接或租约已失效时，丢弃本次重算产物，不改换已签发的放样结果。
        (ARTIFACTS / artifact).unlink(missing_ok=True)
    if keep and previous and previous != artifact:
        # 重跑换用新产物后，清掉上一轮的导出文件。
        (ARTIFACTS / previous).unlink(missing_ok=True)
