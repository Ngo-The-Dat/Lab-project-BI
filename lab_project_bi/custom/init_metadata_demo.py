import os
from pathlib import Path

import duckdb

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

ROOT = Path(os.environ.get("USER_CODE_PATH", "/home/src"))
# DB riêng cho demo/chụp màn hình báo cáo, tách khỏi warehouse/taxi_stage.duckdb
# để bản ghi demo trong etl.loaded_files không làm ETL thật bỏ qua file 2024-01.
DEMO_DB = ROOT / "warehouse" / "metadata_demo.duckdb"


@custom
def init_metadata_demo(*args, **kwargs):
    sql_dir = ROOT / "sql"
    DEMO_DB.parent.mkdir(parents=True, exist_ok=True)

    with duckdb.connect(str(DEMO_DB)) as con:
        for filename in ("init_metadata.sql", "extend_metadata.sql"):
            con.execute((sql_dir / filename).read_text(encoding="utf-8"))

        return con.execute("""
            SELECT rule_code, violation_condition, proposed_action, decision_status
            FROM etl.dq_rule
            ORDER BY rule_code
        """).df()