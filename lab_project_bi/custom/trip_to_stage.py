from lab_project_bi.utils.etl import (
    DATASET_DIR, connect, flow_run, load_if_changed, log_event,
    relative_to_dataset, run_id_of, sha256_files,
)

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

FLOW = "trip_to_stage"
SOURCE = "yellow_taxi_trips"
TRIP_DIR = DATASET_DIR / "Yellow Taxi Trip Record Data"

# Biến đổi một file Parquet thành dòng stage (implementation-plan.md mục 5.4).
# {cbd}: tên cột cbd_congestion_fee nếu file có, ngược lại 0 (file năm 2024).
TRANSFORM_SQL = """
INSERT INTO stage.stg_yellow_taxi_trips (
    VendorID, tpep_pickup_datetime, tpep_dropoff_datetime, passenger_count,
    trip_distance, RatecodeID, store_and_fwd_flag, PULocationID, DOLocationID,
    payment_type, fare_amount, extra, mta_tax, tip_amount, tolls_amount,
    improvement_surcharge, total_amount, congestion_surcharge, airport_fee,
    cbd_congestion_fee,
    trip_duration_sec, speed_mph, passenger_group_code, distance_band_code,
    is_flex_fare, is_outlier_trip, is_negative_amount, source_file
)
WITH src AS (
    SELECT
        CAST(VendorID AS INTEGER)        AS VendorID,
        tpep_pickup_datetime,
        tpep_dropoff_datetime,
        CAST(passenger_count AS INTEGER) AS passenger_count,
        trip_distance,
        CAST(RatecodeID AS INTEGER)      AS RatecodeID,
        store_and_fwd_flag,
        CAST(PULocationID AS INTEGER)    AS PULocationID,
        CAST(DOLocationID AS INTEGER)    AS DOLocationID,
        CAST(payment_type AS INTEGER)    AS payment_type,
        fare_amount, extra, mta_tax, tip_amount, tolls_amount,
        improvement_surcharge, total_amount, congestion_surcharge,
        Airport_fee                      AS airport_fee,
        {cbd}                            AS cbd_congestion_fee,
        CAST(epoch(tpep_dropoff_datetime) - epoch(tpep_pickup_datetime) AS INTEGER)
                                         AS trip_duration_sec
    FROM read_parquet(?)
    -- TRIP_PERIOD: chỉ giữ chuyến đón trong 2024–2025
    WHERE tpep_pickup_datetime >= TIMESTAMP '2024-01-01'
      AND tpep_pickup_datetime <  TIMESTAMP '2026-01-01'
),
calc AS (
    SELECT *,
        CASE WHEN trip_duration_sec > 0
             THEN trip_distance / (trip_duration_sec / 3600.0) END AS speed_mph
    FROM src
)
SELECT
    VendorID, tpep_pickup_datetime, tpep_dropoff_datetime, passenger_count,
    trip_distance, RatecodeID, store_and_fwd_flag, PULocationID, DOLocationID,
    payment_type, fare_amount, extra, mta_tax, tip_amount, tolls_amount,
    improvement_surcharge, total_amount, congestion_surcharge, airport_fee,
    cbd_congestion_fee,
    trip_duration_sec,
    speed_mph,
    -- PASSENGER_UNKNOWN: NULL hoặc <= 0 khách -> nhóm 0
    CASE WHEN passenger_count IS NULL OR passenger_count <= 0 THEN 0
         WHEN passenger_count = 1 THEN 1
         WHEN passenger_count <= 4 THEN 2
         ELSE 3 END                                         AS passenger_group_code,
    CASE WHEN trip_distance IS NULL OR trip_distance <= 0 THEN 0
         WHEN trip_distance < 2  THEN 1
         WHEN trip_distance < 5  THEN 2
         WHEN trip_distance < 10 THEN 3
         ELSE 4 END                                         AS distance_band_code,
    coalesce(payment_type = 0, false)                       AS is_flex_fare,
    -- TRIP_OUTLIER (điều kiện giống etl.dq_rule)
    coalesce(
        tpep_dropoff_datetime <= tpep_pickup_datetime
        OR trip_duration_sec < 60 OR trip_duration_sec > 86400
        OR trip_distance <= 0 OR trip_distance > 100
        OR speed_mph > 80, false)                           AS is_outlier_trip,
    -- NEGATIVE_AMOUNT
    coalesce(fare_amount < 0 OR total_amount < 0, false)    AS is_negative_amount,
    ?                                                       AS source_file
FROM calc
"""

# Số dòng vi phạm từng rule gắn cờ, đếm trên các dòng vừa nạp của file.
FLAG_COUNTS_SQL = """
SELECT
    count(*) FILTER (passenger_group_code = 0),
    count(*) FILTER (is_outlier_trip),
    count(*) FILTER (is_negative_amount)
FROM stage.stg_yellow_taxi_trips
WHERE source_file = ?
"""


def trip_files():
    """24 file tháng, xử lý theo thứ tự tên (năm/tháng)."""
    return sorted(TRIP_DIR.glob("*/*.parquet"))


def load_file(con, run_id, path):
    """Nạp 1 file nếu mới hoặc đổi SHA. Trả về số dòng đã nạp, hoặc None nếu bỏ qua."""
    source_file = relative_to_dataset(path)
    sha = sha256_files(path)
    counts = {}

    def load(con):
        columns = {
            row[0].lower()
            for row in con.execute(
                "DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]
            ).fetchall()
        }
        cbd = "cbd_congestion_fee" if "cbd_congestion_fee" in columns else "0.0"
        counts["total"] = con.execute(
            "SELECT count(*) FROM read_parquet(?)", [str(path)]
        ).fetchone()[0]

        # D2: nạp lại file đổi SHA -> xóa dòng cũ của chính file đó
        con.execute("DELETE FROM stage.stg_yellow_taxi_trips WHERE source_file = ?",
                    [source_file])
        rows = con.execute(TRANSFORM_SQL.format(cbd=cbd),
                           [str(path), source_file]).fetchone()[0]
        (counts["PASSENGER_UNKNOWN"], counts["TRIP_OUTLIER"],
         counts["NEGATIVE_AMOUNT"]) = con.execute(FLAG_COUNTS_SQL, [source_file]).fetchone()
        counts["TRIP_PERIOD"] = counts["total"] - rows
        return rows

    rows = load_if_changed(con, run_id, FLOW, SOURCE, source_file, sha, load)
    if rows is None:
        return None

    log_event(con, run_id, FLOW, "success", rows=rows, message=f"Nạp {source_file}")
    messages = {
        "TRIP_PERIOD": "Loại chuyến đón ngoài 2024–2025",
        "PASSENGER_UNKNOWN": "Xếp nhóm khách Unknown",
        "TRIP_OUTLIER": "Gắn cờ is_outlier_trip",
        "NEGATIVE_AMOUNT": "Gắn cờ is_negative_amount",
    }
    for rule, message in messages.items():
        if counts[rule] > 0:
            log_event(con, run_id, FLOW, "warning", rows=counts[rule],
                      message=f"{message} — {source_file}", rule_code=rule)
    return rows


@custom
def trip_to_stage(*args, **kwargs):
    """Luồng trip_to_stage — nạp tăng dần theo file (mục 5.4).

    Mỗi file một giao dịch: dòng stage và etl.loaded_files cùng COMMIT/ROLLBACK.
    File có SHA trùng lần nạp trước được bỏ qua.
    """
    run_id = run_id_of(args)
    loaded, skipped = [], []

    with connect() as con:
        with flow_run(con, run_id, FLOW, SOURCE) as stats:
            for path in trip_files():
                rows = load_file(con, run_id, path)
                if rows is None:
                    skipped.append(path.name)
                else:
                    loaded.append(path.name)
                    stats["rows"] += rows
            stats["message"] = f"Nạp {len(loaded)} file, bỏ qua {len(skipped)} file"

    return {
        "run_id": run_id, "flow": FLOW, "rows": stats["rows"],
        "message": stats["message"], "loaded_files": loaded,
    }
