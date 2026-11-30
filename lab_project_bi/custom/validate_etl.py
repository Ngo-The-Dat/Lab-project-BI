import pandas as pd

from lab_project_bi.utils.etl import DATASET_DIR, attach_dds, connect, relative_to_dataset

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

TRIP_DIR = DATASET_DIR / "Yellow Taxi Trip Record Data"
PERIOD = "tpep_pickup_datetime >= TIMESTAMP '2024-01-01' AND tpep_pickup_datetime < TIMESTAMP '2026-01-01'"

# Cột FK trên Fact -> (bảng Dim, khóa)
FACT_FKS = {
    "Pickup_Date_Key": ("Dim_Date", "Date_Key"),
    "Dropoff_Date_Key": ("Dim_Date", "Date_Key"),
    "Pickup_Time_Key": ("Dim_Time", "Time_Key"),
    "Dropoff_Time_Key": ("Dim_Time", "Time_Key"),
    "PU_Location_Key": ("Dim_Location", "Location_Key"),
    "DO_Location_Key": ("Dim_Location", "Location_Key"),
    "Vendor_Key": ("Dim_Vendor", "Vendor_Key"),
    "RateCode_Key": ("Dim_RateCode", "RateCode_Key"),
    "Payment_Type_Key": ("Dim_PaymentType", "Payment_Type_Key"),
    "Trip_Profile_Key": ("Dim_TripProfile", "Trip_Profile_Key"),
}

# Đối chiếu một file: nguồn Parquet -> stage -> Fact.
# - Parquet trong kỳ = stage = loaded_files.rows_loaded   (TRIP_PERIOD)
# - stage khử trùng = Fact; tiền khớp sau khử trùng        (DUPLICATE_TRIP)
PER_FILE_SQL = f"""
WITH src AS (
    SELECT count(*) AS n, count(*) FILTER ({PERIOD}) AS n_period FROM read_parquet($path)
),
stg AS (SELECT count(*) AS n FROM stage.stg_yellow_taxi_trips WHERE source_file = $file),
stg_distinct AS (
    SELECT count(*) AS n, sum(total_amount) AS amt
    FROM (SELECT DISTINCT * FROM stage.stg_yellow_taxi_trips WHERE source_file = $file)
),
fact AS (
    SELECT count(*) AS n, sum(total_amount) AS amt
    FROM dds.Fact_TaxiTrip WHERE Source_File = $file
),
meta AS (
    SELECT max(rows_loaded) AS n FROM etl.loaded_files
    WHERE source_name = 'yellow_taxi_trips' AND source_file = $file
)
SELECT src.n, src.n_period, stg.n, meta.n, stg_distinct.n, fact.n, stg_distinct.amt, fact.amt
FROM src, stg, stg_distinct, fact, meta
"""


def check(results, name, expected, actual, ok=None):
    ok = (expected == actual) if ok is None else ok
    results.append((name, str(expected), str(actual), "PASS" if ok else "FAIL"))


@custom
def validate_etl(*args, **kwargs):
    """Đối soát sau khi nạp đủ (implementation-plan.md mục 8).

    Tự tính lại từ Parquet và stage, không dựa vào event_log (log có thể chứa
    lần nạp cũ của file đã nạp lại). Có mục FAIL -> raise để Mage dừng, không xuất.
    Chạy sau pipeline etl_taxi; chỉ đọc dữ liệu.
    """
    results = []
    with connect() as con:
        attach_dds(con)
        q = lambda sql, params=None: con.execute(sql, params or []).fetchall()

        # 1. Đủ file: mọi Parquet nguồn đều đã vào stage, và Fact có đúng các file đó
        disk = sorted(relative_to_dataset(p) for p in TRIP_DIR.glob("*/*.parquet"))
        loaded = [r[0] for r in q("""SELECT source_file FROM etl.loaded_files
                                     WHERE source_name = 'yellow_taxi_trips' ORDER BY 1""")]
        # File không có chuyến nào trong kỳ (rows_loaded = 0) hợp lệ là không có dòng Fact.
        non_empty = [r[0] for r in q("""SELECT source_file FROM etl.loaded_files
                                        WHERE source_name = 'yellow_taxi_trips' AND rows_loaded > 0
                                        ORDER BY 1""")]
        in_fact = [r[0] for r in q("SELECT DISTINCT Source_File FROM dds.Fact_TaxiTrip ORDER BY 1")]
        check(results, "Số file Parquet đã vào stage", len(disk), len(loaded), disk == loaded)
        check(results, "Số file có trong Fact (file có dòng trong kỳ)", len(non_empty), len(in_fact),
              non_empty == in_fact)

        # 2. LSET/CET: luồng Fact đã chạy hết (lset = cet của nguồn 'stage')
        lset, cet = q("SELECT lset, cet FROM etl.metadata WHERE source_name = 'stage'")[0]
        check(results, "stage_to_dds_fact chạy hết (lset = cet)", cet, lset, lset is not None and lset == cet)

        # 3. Đối chiếu theo từng file
        totals = dict(src=0, period=0, stage=0, distinct=0, fact=0)
        bad_files = []
        for source_file in loaded:
            path = str(DATASET_DIR / source_file)
            src, period, stage, meta, distinct, fact, amt_distinct, amt_fact = con.execute(
                PER_FILE_SQL, {"path": path, "file": source_file}
            ).fetchone()
            # Cộng số thực theo thứ tự khác nhau lệch rất nhỏ (cỡ 1e-9 tương đối);
            # ngưỡng 1 cent hoặc 1e-9 × tổng đủ phát hiện một chuyến bị sai tiền.
            amt_ok = abs((amt_distinct or 0) - (amt_fact or 0)) <= max(0.01, 1e-9 * abs(amt_distinct or 0))
            if not (period == stage == meta and distinct == fact and amt_ok):
                bad_files.append(source_file.rsplit("/", 1)[-1])
            for key, value in zip(totals, (src, period, stage, distinct, fact)):
                totals[key] += value
        check(results, "File lệch (Parquet trong kỳ = stage = loaded_files; stage khử trùng = Fact; tiền)",
              [], bad_files)
        check(results, "TRIP_PERIOD: Parquet − stage = số chuyến ngoài kỳ",
              totals["src"] - totals["period"], totals["src"] - totals["stage"])
        check(results, "DUPLICATE_TRIP: stage − Fact = số dòng trùng",
              totals["stage"] - totals["distinct"], totals["stage"] - totals["fact"])
        results.append(("Tổng: Parquet / stage / Fact", "", f"{totals['src']:,} / {totals['stage']:,} / {totals['fact']:,}", "INFO"))

        # 4. Khóa: PK không trùng, không khóa mồ côi (FK đã chặn, kiểm tra lại)
        n, n_key = q("SELECT count(*), count(DISTINCT Trip_Fact_Key) FROM dds.Fact_TaxiTrip")[0]
        check(results, "Trip_Fact_Key không trùng", n, n_key)
        orphan = {
            col: q(f"""SELECT count(*) FROM dds.Fact_TaxiTrip f
                       ANTI JOIN dds.{dim} d ON f.{col} = d.{key}""")[0][0]
            for col, (dim, key) in FACT_FKS.items()
        }
        check(results, "Khóa mồ côi theo 10 FK", 0, sum(orphan.values()))
        check(results, "Dim_Location (265 zone + dòng -1)", 266, q("SELECT count(*) FROM dds.Dim_Location")[0][0])

        # 5. Thông tin (không PASS/FAIL): khóa -1 và cờ chất lượng, đối chiếu Report mục 1.1
        unknown, outlier, negative, flex = q("""
            SELECT count(*) FILTER (Pickup_Date_Key = -1 OR Dropoff_Date_Key = -1
                                    OR PU_Location_Key = -1 OR DO_Location_Key = -1
                                    OR Vendor_Key = -1 OR RateCode_Key = -1 OR Payment_Type_Key = -1),
                   count(*) FILTER (is_outlier_trip), count(*) FILTER (is_negative_amount),
                   count(*) FILTER (is_flex_fare)
            FROM dds.Fact_TaxiTrip""")[0]
        results.append(("Fact dùng khóa -1", "", f"{unknown:,}", "INFO"))
        results.append(("Cờ trên Fact: outlier / tiền âm / Flex Fare",
                        "Report: ~3,06tr / 3.587.479 (gồm ngoài kỳ) / 15.703.126",
                        f"{outlier:,} / {negative:,} / {flex:,}", "INFO"))

    report = pd.DataFrame(results, columns=["kiem_tra", "ky_vong", "thuc_te", "ket_qua"])
    print(report.to_string(index=False))
    failed = report[report["ket_qua"] == "FAIL"]
    if not failed.empty:
        raise AssertionError("Đối soát thất bại:\n" + failed.to_string(index=False))
    return report
