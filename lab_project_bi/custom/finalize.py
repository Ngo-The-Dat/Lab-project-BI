import pandas as pd

from lab_project_bi.utils.etl import FLOW_DONE, attach_dds, connect, run_id_of

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

TABLES_SQL = """
SELECT database_name, schema_name, table_name
FROM duckdb_tables()
WHERE (database_name = 'dds' AND schema_name = 'main')
   OR schema_name = 'stage'
ORDER BY database_name DESC, table_name
"""

# Mỗi luồng ghi 'success' cho từng file VÀ một dòng tổng kết bắt đầu bằng FLOW_DONE.
# - Có 'failed'                 -> failed
# - Có dòng tổng kết            -> success, số dòng lấy từ dòng tổng kết (không cộng trùng)
# - Không có cả hai             -> dừng giữa chừng (vd. tiến trình bị kill, hoặc
#                                  DuckDB hết bộ nhớ đến mức không ghi được log failed)
FLOWS_SQL = """
SELECT
    flow_code,
    CASE WHEN bool_or(result = 'failed') THEN 'failed'
         WHEN bool_or(result = 'success' AND starts_with(message, $done)) THEN 'success'
         ELSE 'dừng giữa chừng' END                                         AS ket_qua,
    arg_max(rows_affected, logged_at)
        FILTER (result = 'success' AND starts_with(message, $done))         AS so_dong,
    arg_max(message, logged_at) FILTER (result IN ('success', 'failed'))    AS thong_diep,
    count(*) FILTER (result = 'success' AND NOT starts_with(message, $done)) AS so_file,
    count(*) FILTER (result = 'warning')                                    AS so_canh_bao,
    round(epoch(max(logged_at) - min(logged_at)), 1)                        AS giay
FROM etl.event_log
WHERE run_id = $run_id
GROUP BY flow_code
ORDER BY min(logged_at)
"""

# Cảnh báo ghi theo từng file nên cộng lại không bị trùng.
# rule_code NULL = nạp lại file do SHA-256 đổi (D2).
WARNINGS_SQL = """
SELECT flow_code, coalesce(rule_code, 'NẠP LẠI (SHA đổi)') AS rule_code,
       count(*) AS so_file, sum(rows_affected) AS so_dong
FROM etl.event_log
WHERE run_id = ? AND result = 'warning'
GROUP BY ALL
ORDER BY flow_code, rule_code
"""


@custom
def finalize(*args, **kwargs):
    """Tóm tắt một lượt chạy cho giao diện Mage (implementation-plan.md mục 6.3).

    Chỉ đọc: không ghi event_log, vì không có luồng nào đại diện cho cả lượt chạy (R3).
    Trả về 1 bảng dạng (muc, doi_tuong, chi_tiet, gia_tri).
    """
    run_id = run_id_of(args)
    rows = [("0. Lượt chạy", "run_id", run_id, None)]

    with connect() as con:
        attach_dds(con)

        for db, schema, table in con.execute(TABLES_SQL).fetchall():
            count = con.execute(f'SELECT count(*) FROM "{db}"."{schema}"."{table}"').fetchone()[0]
            rows.append(("1. Số dòng", f"{db}.{schema}.{table}", None, count))

        flows = con.execute(FLOWS_SQL, {"run_id": run_id, "done": FLOW_DONE}).fetchall()
        for flow, result, n, message, files, warnings, secs in flows:
            message = (message or "").removeprefix(FLOW_DONE)
            # Chỉ luồng nạp theo file (trip_to_stage, stage_to_dds_fact) ghi success từng file
            files_text = f"{files} file, " if files else ""
            rows.append((
                "2. Luồng", flow,
                f"{result} — {message} ({files_text}{warnings} cảnh báo, {secs}s)", n,
            ))

        for flow, rule, files, n in con.execute(WARNINGS_SQL, [run_id]).fetchall():
            rows.append(("3. Cảnh báo", rule, f"{flow} — {files} file", n))

    summary = pd.DataFrame(rows, columns=["muc", "doi_tuong", "chi_tiet", "gia_tri"])
    summary["gia_tri"] = summary["gia_tri"].astype("Int64")
    return summary
