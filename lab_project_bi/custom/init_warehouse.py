import duckdb
import pandas as pd

from lab_project_bi.utils.etl import BUILD_PLAN, run_scripts

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom


def table_inventory(db_path):
    """Liệt kê bảng và số dòng trong 1 file DuckDB."""
    with duckdb.connect(str(db_path), read_only=True) as con:
        tables = con.execute("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE'
            ORDER BY table_schema, table_name
        """).fetchall()
        return [
            (
                db_path.name,
                schema,
                table,
                con.execute(f'SELECT count(*) FROM "{schema}"."{table}"').fetchone()[0],
            )
            for schema, table in tables
        ]


@custom
def init_warehouse(*args, **kwargs):
    # Danh sách script và vị trí 2 file DB nằm ở lab_project_bi/utils/etl.py
    # (dùng chung với block prepare của pipeline etl_taxi).
    for db_path, scripts in BUILD_PLAN:
        run_scripts(db_path, scripts)

    rows = []
    for db_path, _ in BUILD_PLAN:
        rows.extend(table_inventory(db_path))

    return pd.DataFrame(rows, columns=["database", "schema", "table", "rows"])
