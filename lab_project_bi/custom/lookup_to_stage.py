from lab_project_bi.utils.etl import (
    DATASET_DIR, connect, flow_run, load_if_changed, relative_to_dataset,
    run_id_of, sha256_files,
)

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

FLOW = "lookup_to_stage"
SOURCE = "taxi_zone_lookup"
LOOKUP_CSV = DATASET_DIR / "taxi+_zone_lookup.csv"


@custom
def lookup_to_stage(*args, **kwargs):
    """Luồng lookup_to_stage — full refresh khi file đổi (mục 5.2).

    Đọc mọi cột dạng chuỗi để giữ nguyên 'N/A' (không biến thành NULL);
    chuẩn hóa 'N/A' -> 'Unknown' làm ở stage_to_dds_dim (D5).
    """
    run_id = run_id_of(args)
    source_file = relative_to_dataset(LOOKUP_CSV)
    sha = sha256_files(LOOKUP_CSV)

    def load(con):
        con.execute("DELETE FROM stage.stg_taxi_zone_lookup")
        con.execute("""
            INSERT INTO stage.stg_taxi_zone_lookup
                (LocationID, Borough, Zone, service_zone, source_file)
            SELECT CAST(LocationID AS INTEGER), Borough, Zone, service_zone, ?
            FROM read_csv(?, header = true, all_varchar = true)
        """, [source_file, str(LOOKUP_CSV)])
        return con.execute("SELECT count(*) FROM stage.stg_taxi_zone_lookup").fetchone()[0]

    with connect() as con:
        with flow_run(con, run_id, FLOW, SOURCE) as stats:
            rows = load_if_changed(con, run_id, FLOW, SOURCE, source_file, sha, load)
            if rows is None:
                stats["message"] = f"Bỏ qua {source_file}: SHA-256 không đổi"
            else:
                stats["rows"] = rows
                stats["message"] = f"Nạp {source_file}"

    return {"run_id": run_id, "flow": FLOW, "rows": stats["rows"], "message": stats["message"]}
