"""初始表结构与就地升级。

新卷直接建表；已有卷若缺少后加的约束，就地创建唯一索引。
历史数据里失败的旧单不占位，保留可查询；同批读数的成功单只保留最早一张。
"""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, Run, Review, Event)


def _upgrade_runs(engine):
    """为已有 runs 表补上「同一批读数只形成一张有效校订单」的唯一索引。"""
    inspector = inspect(engine)
    if "runs" not in inspector.get_table_names():
        return
    indexes = {item["name"] for item in inspector.get_indexes("runs")}
    constraints = {item["name"] for item in inspector.get_unique_constraints("runs")}
    if "one_run_per_input" in indexes or "one_run_per_input" in constraints:
        return
    stamp = "now()" if engine.dialect.name == "postgresql" else "CURRENT_TIMESTAMP"
    with engine.begin() as connection:
        # 历史重复单：保留每批同参数最早的一张，其余并入最早一张。
        connection.execute(text(f"""
            UPDATE runs SET status = 'failed',
                   error = '同一批读数已并入更早的校订单。',
                   finished_at = {stamp}
             WHERE id IN (
                SELECT id FROM (
                    SELECT id, row_number() OVER (
                        PARTITION BY dataset_id, parameter ORDER BY created_at, id
                    ) AS rn FROM runs WHERE status <> 'failed'
                ) ranked WHERE rn > 1
             )
        """))
        connection.execute(text(
            "CREATE UNIQUE INDEX one_run_per_input ON runs (dataset_id, parameter) "
            "WHERE status <> 'failed'"
        ))


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    _upgrade_runs(engine)
