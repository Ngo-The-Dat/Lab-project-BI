from lab_project_bi.utils.etl import attach_dds, connect, flow_run, log_event, run_id_of

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

FLOW = "stage_to_dds_fact"
SOURCE = "stage"

# LSET/CET của nguồn 'stage': chọn các file trip nạp vào stage trong (lset, cet].
# cet vừa được flow_run đặt = now(), tức sau khi trip_to_stage đã xong (R1).
FILES_TO_LOAD_SQL = """
SELECT f.source_file
FROM etl.loaded_files f, etl.metadata m
WHERE m.source_name = 'stage'
  AND f.source_name = 'yellow_taxi_trips'
  AND f.loaded_at >  coalesce(m.lset, '-infinity'::TIMESTAMPTZ)
  AND f.loaded_at <= m.cet
ORDER BY f.source_file
"""

# Một file stage -> Fact (mục 6.2).
# DUPLICATE_TRIP: SELECT DISTINCT trên mọi cột stage của file (cột suy diễn
# tính từ 20 cột gốc nên DISTINCT toàn dòng = DISTINCT trên 20 cột gốc).
# Khóa không tra được -> -1 (LOCATION_LOOKUP cho Location; các Dim khác là lưới an toàn).
INSERT_FACT_SQL = """
INSERT INTO dds.Fact_TaxiTrip (
    Pickup_Date_Key, Dropoff_Date_Key, Pickup_Time_Key, Dropoff_Time_Key,
    PU_Location_Key, DO_Location_Key, Vendor_Key, RateCode_Key,
    Payment_Type_Key, Trip_Profile_Key,
    store_and_fwd_flag, trip_count, trip_duration_sec,
    passenger_count, trip_distance, fare_amount, extra, mta_tax, tip_amount,
    tolls_amount, improvement_surcharge, congestion_surcharge, airport_fee,
    cbd_congestion_fee, total_amount,
    is_outlier_trip, is_negative_amount, is_flex_fare, Source_File
)
WITH t AS (
    SELECT DISTINCT * FROM stage.stg_yellow_taxi_trips WHERE source_file = ?
)
SELECT
    coalesce(pd.Date_Key, -1),
    coalesce(dd.Date_Key, -1),
    hour(t.tpep_pickup_datetime),     -- 0..23 khớp trực tiếp Dim_Time.Time_Key
    hour(t.tpep_dropoff_datetime),
    coalesce(pu.Location_Key, -1),
    coalesce(dl.Location_Key, -1),
    coalesce(v.Vendor_Key, -1),
    coalesce(r.RateCode_Key, -1),
    coalesce(p.Payment_Type_Key, -1),
    tp.Trip_Profile_Key,              -- 20 tổ hợp phủ đủ mọi mã nhóm/dải
    t.store_and_fwd_flag, 1, t.trip_duration_sec,
    t.passenger_count, t.trip_distance, t.fare_amount, t.extra, t.mta_tax, t.tip_amount,
    t.tolls_amount, t.improvement_surcharge, t.congestion_surcharge, t.airport_fee,
    t.cbd_congestion_fee, t.total_amount,
    t.is_outlier_trip, t.is_negative_amount, t.is_flex_fare, t.source_file
FROM t
LEFT JOIN dds.Dim_Date        pd ON pd.Full_Date  = CAST(t.tpep_pickup_datetime AS DATE)
LEFT JOIN dds.Dim_Date        dd ON dd.Full_Date  = CAST(t.tpep_dropoff_datetime AS DATE)
LEFT JOIN dds.Dim_Location    pu ON pu.LocationID = t.PULocationID
LEFT JOIN dds.Dim_Location    dl ON dl.LocationID = t.DOLocationID
LEFT JOIN dds.Dim_Vendor      v  ON v.VendorID    = t.VendorID
LEFT JOIN dds.Dim_RateCode    r  ON r.RatecodeID  = coalesce(t.RatecodeID, 99)   -- D6
LEFT JOIN dds.Dim_PaymentType p  ON p.payment_type = t.payment_type
LEFT JOIN dds.Dim_TripProfile tp ON tp.Passenger_Group_Code = t.passenger_group_code
                                AND tp.Distance_Band_Code   = t.distance_band_code
"""

LOCATION_MISS_SQL = """
SELECT count(*) FROM dds.Fact_TaxiTrip
WHERE Source_File = ? AND (PU_Location_Key = -1 OR DO_Location_Key = -1)
"""


def files_to_load(con):
    return [row[0] for row in con.execute(FILES_TO_LOAD_SQL).fetchall()]


def load_fact_file(con, run_id, source_file):
    """Nạp lại Fact của 1 file trong 1 giao dịch chỉ ghi dds; log sau COMMIT."""
    stage_rows = con.execute(
        "SELECT count(*) FROM stage.stg_yellow_taxi_trips WHERE source_file = ?",
        [source_file],
    ).fetchone()[0]

    con.execute("BEGIN")
    con.execute("DELETE FROM dds.Fact_TaxiTrip WHERE Source_File = ?", [source_file])
    rows = con.execute(INSERT_FACT_SQL, [source_file]).fetchone()[0]
    location_miss = con.execute(LOCATION_MISS_SQL, [source_file]).fetchone()[0]
    con.execute("COMMIT")

    log_event(con, run_id, FLOW, "success", rows=rows, message=f"Nạp Fact {source_file}")
    if stage_rows > rows:
        log_event(con, run_id, FLOW, "warning", rows=stage_rows - rows, rule_code="DUPLICATE_TRIP",
                  message=f"Bỏ dòng trùng hoàn toàn — {source_file}")
    if location_miss > 0:
        log_event(con, run_id, FLOW, "warning", rows=location_miss, rule_code="LOCATION_LOOKUP",
                  message=f"Dùng khóa -1 cho mã đón/trả không tra được — {source_file}")
    return rows


@custom
def stage_to_dds_fact(*args, **kwargs):
    """Luồng stage_to_dds_fact — nạp Fact tăng dần theo LSET/CET của nguồn 'stage' (mục 6.2).

    File có trong (lset, cet] được nạp lại trọn vẹn (DELETE theo Source_File rồi INSERT),
    nên lỗi giữa chừng chỉ cần chạy lại: lset chưa đổi, file đó được xử lý lại.
    """
    run_id = run_id_of(args)
    loaded = []

    with connect() as con:
        attach_dds(con)
        with flow_run(con, run_id, FLOW, SOURCE) as stats:
            for source_file in files_to_load(con):
                stats["rows"] += load_fact_file(con, run_id, source_file)
                loaded.append(source_file.rsplit("/", 1)[-1])
            stats["message"] = f"Nạp Fact cho {len(loaded)} file"

    return {
        "run_id": run_id, "flow": FLOW, "rows": stats["rows"],
        "message": stats["message"], "loaded_files": loaded,
    }
