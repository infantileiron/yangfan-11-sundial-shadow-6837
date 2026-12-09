import logging
import time

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.constants.workflow import Stage
from src.models.review import Review
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def existing(db, dataset_id, parameter, lock=False):
    query = select(Run).where(Run.dataset_id == dataset_id, Run.parameter == parameter)
    return db.scalar(query.with_for_update() if lock else query)


def _reset(run):
    """把失败/中断的单放回队列；单号与已签发记录保持不变。"""
    run.status = Stage.QUEUED.value
    run.attempts = 0
    run.error = None
    run.lease = None
    run.started_at = None
    run.finished_at = None


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    # 两名分析员同时提交同一批读数：唯一键 (dataset_id, parameter) 只允许一张单；
    # 输掉竞争的一方回滚后取回同一张单，绝不形成第二张。
    for attempt in range(8):
        created = wake_needed = False
        try:
            with Session.begin() as db:
                datasets.require(db, body.dataset_id)
                run = existing(db, body.dataset_id, body.parameter, lock=True)
                if run is None:
                    run = Run(dataset_id=body.dataset_id, label=body.label,
                              parameter=body.parameter, actor=actor)
                    db.add(run)
                    db.flush()
                    record(db, actor, "run_queued", run.id)
                    created = wake_needed = True
                elif run.status == Stage.FAILED.value:
                    # 中断后重跑同一张单：复用原单号，不另立交接。
                    _reset(run)
                    record(db, actor, "run_requeued", run.id)
                    wake_needed = True
                # 已成功或正在排队/运行的单原样返回，避免打乱正在进行的计算。
                response = run_view(run)
        except IntegrityError:
            time.sleep(0.05 * (attempt + 1))
            continue
        if wake_needed:
            wake(run.id)
        return response
    raise HTTPException(409, "同一批读数正在提交，请稍后读取该校订单。")


def wake(run_id):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run_id)


def requeue_failed(run_id, actor):
    """中断或失败后重跑同一张单：复用原单号、attempts 归零，不新建校订单。

    已有成功产物或已签发交接的单不重算，以免改换已签发的放样结果；
    交给 POST /api/runs 时也只复用同批读数的这一张单。
    """
    with Session.begin() as db:
        run = db.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run is None:
            raise HTTPException(404, "计算单不存在。")
        if db.scalar(select(Review.id).where(Review.run_id == run_id)) is not None \
                or (run.result is not None and run.artifact is not None):
            raise HTTPException(409, "此计算单已有放样结果或交接决定，不可重新排队。")
        # 中断或失败的单（含仍显示 running 的僵尸租约）都放回队列，复用原单号。
        _reset(run)
        record(db, actor, "run_requeued", run.id)
        response = run_view(run)
    wake(run.id)
    return response
