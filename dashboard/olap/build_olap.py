"""Tầng OLAP tính sẵn cho dashboard Power BI.

Đọc DDS dạng Parquet (warehouse/dds_export của nhóm, hoặc warehouse/dds_local do
rebuild_dds.py dựng lại), rồi ghi ra warehouse/olap/:

  Cuboid (bảng tổng hợp, mỗi bảng là một grouping set của Fact_TaxiTrip):
    Agg_Ngay     ngày đón × zone đón × hãng × thanh toán × loại giá × hồ sơ chuyến × 2 cờ
    Agg_Don_Gio  ngày đón × giờ đón × zone đón × hãng
    Agg_Tra_Gio  ngày trả × giờ trả × zone trả
    Agg_Tuyen    tháng đón × zone đón × zone trả × hãng
  Dimension: các Dim của DDS (giữ nguyên cột) cộng thuộc tính hiển thị tiếng Việt,
    Dim_Location có thêm diện tích (km²), Dim_Tuyen là chiều tuyến suy ra từ Agg_Tuyen.
  taxi_zones.topojson: bản đồ cho Shape Map (khóa = LocationID dạng chuỗi).
  _dap_an.json: số liệu tính thẳng trên Fact để đối chiếu với measure DAX.

Quy ước "hợp lệ" giống README bàn giao và Report 4.3.2:
  *_no : không outlier            -> tốc độ, quãng đường TB, thời gian TB
  *_hl : không outlier, không âm  -> doanh thu mỗi chuyến

Chạy:  python dashboard/olap/build_olap.py [--dds warehouse/dds_local] [--out warehouse/olap]
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[2]
TOTAL_TRIPS = 89_892_258        # Fact sau đối soát (implementation-plan.md mục 12)

MONEY = ("fare_amount", "extra", "mta_tax", "tip_amount", "tolls_amount",
         "improvement_surcharge", "congestion_surcharge", "airport_fee",
         "cbd_congestion_fee", "total_amount")


def money(expr, alias):
    return f"CAST(round(sum({expr}), 2) AS DECIMAL(18,2)) AS {alias}"


CUBOIDS = {
    "Agg_Ngay": f"""
        SELECT Pickup_Date_Key, PU_Location_Key, Vendor_Key, Payment_Type_Key,
               RateCode_Key, Trip_Profile_Key, is_outlier_trip, is_negative_amount,
               CAST(sum(trip_count) AS BIGINT)        AS trip_count,
               CAST(sum(passenger_count) AS BIGINT)   AS passenger_count,
               CAST(round(sum(trip_distance), 2) AS DECIMAL(18,2)) AS trip_distance,
               CAST(sum(trip_duration_sec) AS BIGINT) AS trip_duration_sec,
               {', '.join(money(c, c) for c in MONEY)}
        FROM fact GROUP BY ALL""",
    "Agg_Don_Gio": f"""
        SELECT Pickup_Date_Key, Pickup_Time_Key, PU_Location_Key, Vendor_Key,
               CAST(sum(trip_count) AS BIGINT)      AS trip_count,
               CAST(sum(passenger_count) AS BIGINT) AS passenger_count,
               {money('total_amount', 'total_amount')},
               CAST(count(*) FILTER (hl) AS BIGINT) AS trip_count_hl,
               {money('total_amount) FILTER (hl', 'total_amount_hl')},
               CAST(count(*) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_count_no,
               CAST(round(sum(trip_distance) FILTER (NOT is_outlier_trip), 2) AS DECIMAL(18,2)) AS trip_distance_no,
               CAST(sum(trip_duration_sec) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_duration_no
        FROM fact GROUP BY ALL""",
    "Agg_Tra_Gio": """
        SELECT Dropoff_Date_Key, Dropoff_Time_Key, DO_Location_Key,
               CAST(sum(trip_count) AS BIGINT)      AS trip_count,
               CAST(sum(passenger_count) AS BIGINT) AS passenger_count
        FROM fact GROUP BY ALL""",
    "Agg_Tuyen": f"""
        SELECT CASE WHEN Pickup_Date_Key = -1 THEN -1
                    ELSE Pickup_Date_Key // 100 * 100 + 1 END AS Pickup_Month_Key,
               PU_Location_Key, DO_Location_Key,
               PU_Location_Key * 1000 + DO_Location_Key        AS Route_Key,
               Vendor_Key,
               CAST(sum(trip_count) AS BIGINT) AS trip_count,
               {money('total_amount', 'total_amount')},
               CAST(count(*) FILTER (hl) AS BIGINT) AS trip_count_hl,
               {money('total_amount) FILTER (hl', 'total_amount_hl')},
               CAST(count(*) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_count_no,
               CAST(round(sum(trip_distance) FILTER (NOT is_outlier_trip), 2) AS DECIMAL(18,2)) AS trip_distance_no,
               CAST(sum(trip_duration_sec) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_duration_no
        FROM fact GROUP BY ALL""",
}

DIM_SQL = {
    "Dim_Date": """
        SELECT *,
            'T' || Month_Num                                   AS "Tháng",
            'Quý ' || Quarter_Num                              AS "Quý",
            ['Thứ 2','Thứ 3','Thứ 4','Thứ 5','Thứ 6','Thứ 7','Chủ nhật'][Day_Of_Week_Num] AS "Thứ",
            CASE Is_Weekend WHEN 'Weekend' THEN 'Cuối tuần' ELSE 'Ngày thường' END AS "Loại ngày",
            CASE WHEN Is_Weekend = 'Weekend' THEN 2 ELSE 1 END AS Loai_Ngay_Sort,
            strftime(Full_Date, '%Y-%m')                       AS "Năm-Tháng",
            Year * 100 + Month_Num                             AS YearMonth,
            Date_Key // 100 * 100 + 1                          AS Month_Start_Key
        FROM read_parquet('{dds}/Dim_Date.parquet')
        WHERE Date_Key <> -1""",
    "Dim_Time": """
        SELECT *,
            CASE Time_Of_Day_Bucket WHEN 'Morning' THEN 'Sáng (6–11h)'
                 WHEN 'Afternoon' THEN 'Chiều (12–17h)' WHEN 'Evening' THEN 'Tối (18–21h)'
                 WHEN 'Night' THEN 'Đêm (22–5h)' ELSE 'Không xác định' END AS "Buổi",
            CASE WHEN Hour_24 IS NULL THEN 'Không xác định'
                 ELSE lpad(CAST(Hour_24 AS VARCHAR), 2, '0') || 'h' END AS "Giờ"
        FROM read_parquet('{dds}/Dim_Time.parquet')
        WHERE Time_Key <> -1""",
    "Dim_Location": """
        WITH l AS (SELECT * EXCLUDE (Geometry_Polygon),
                          Geometry_Polygon IS NOT NULL AS Co_Ranh_Gioi,
                          CASE WHEN Geometry_Polygon IS NULL THEN NULL ELSE
                               round(ST_Area(ST_Transform(ST_GeomFromText(Geometry_Polygon),
                                     'EPSG:4326', 'EPSG:2263', always_xy := true)) * 0.09290304 / 1e6, 4)
                          END AS Area_km2
                   FROM read_parquet('{dds}/Dim_Location.parquet'))
        SELECT *,
            CASE WHEN count(*) OVER (PARTITION BY Zone_Name) > 1
                 THEN Zone_Name || ' (' || LocationID || ')' ELSE Zone_Name END AS "Tên zone",
            CAST(LocationID AS VARCHAR)                                      AS "Mã bản đồ"
        FROM l""",
    "Dim_Vendor": """
        SELECT *,
            CASE WHEN VendorID IS NULL THEN 'Không xác định' WHEN VendorID = 1 THEN 'CMT'
                 WHEN VendorID = 2 THEN 'Curb (VTS)' ELSE 'Khác' END AS "Hãng",
            CASE VendorID WHEN 1 THEN 1 WHEN 2 THEN 2 ELSE 3 END AS Hang_Sort
        FROM read_parquet('{dds}/Dim_Vendor.parquet')""",
    "Dim_RateCode": "SELECT * FROM read_parquet('{dds}/Dim_RateCode.parquet')",
    "Dim_PaymentType": """
        SELECT *,
            CASE WHEN payment_type IS NULL THEN 'Không xác định' WHEN payment_type = 1 THEN 'Thẻ tín dụng'
                 WHEN payment_type = 2 THEN 'Tiền mặt' WHEN payment_type = 0 THEN 'Flex Fare'
                 ELSE 'Khác' END                                 AS "Nhóm thanh toán",
            CASE payment_type WHEN 1 THEN 1 WHEN 2 THEN 2 WHEN 0 THEN 3 ELSE 4 END AS Nhom_TT_Sort
        FROM read_parquet('{dds}/Dim_PaymentType.parquet')""",
    "Dim_TripProfile": "SELECT * FROM read_parquet('{dds}/Dim_TripProfile.parquet')",
}

DIM_TUYEN_SQL = """
    SELECT DISTINCT t.Route_Key, t.PU_Location_Key, t.DO_Location_Key,
        pu."Tên zone" || ' → ' || dl."Tên zone"  AS "Tuyến",
        pu."Tên zone" AS "Zone đón", dl."Tên zone" AS "Zone trả",
        pu.Borough_Name AS "Quận đón", dl.Borough_Name AS "Quận trả",
        CASE WHEN t.PU_Location_Key = t.DO_Location_Key THEN 'Trong cùng zone'
             WHEN pu.Borough_Name = dl.Borough_Name THEN 'Trong cùng quận'
             ELSE 'Liên quận' END AS "Loại tuyến"
    FROM read_parquet('{out}/Agg_Tuyen.parquet') t
    JOIN read_parquet('{out}/Dim_Location.parquet') pu ON pu.Location_Key = t.PU_Location_Key
    JOIN read_parquet('{out}/Dim_Location.parquet') dl ON dl.Location_Key = t.DO_Location_Key
"""


def copy(con, sql, target):
    con.execute(f"COPY ({sql}) TO '{target.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    return con.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0]


def write_topojson(src, target):
    """Thêm id = LocationID dạng chuỗi để Shape Map khớp với cột 'Mã bản đồ'."""
    topo = json.loads(src.read_text(encoding="utf-8"))
    for geom in topo["objects"]["taxi_zones"]["geometries"]:
        key = str(geom["properties"]["LocationID"])
        geom["id"] = key
        geom["properties"]["Key"] = key
    target.write_text(json.dumps(topo, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(topo["objects"]["taxi_zones"]["geometries"])


def answer_key(con):
    """Đáp án tính thẳng trên Fact (không qua cuboid) để kiểm tra measure trong Power BI."""
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    month = """
        SELECT Pickup_Date_Key // 100 AS ym, sum(trip_count) trips, round(sum(total_amount), 2) rev,
               round(sum(total_amount) FILTER (hl) / count(*) FILTER (hl), 4) rpt
        FROM fact GROUP BY 1 ORDER BY 1"""
    rate = """
        SELECT r.RateCode_Name,
               round(sum(f.tip_amount) FILTER (p.payment_type = 1 AND NOT f.is_outlier_trip)
                     / sum(f.fare_amount) FILTER (p.payment_type = 1 AND NOT f.is_outlier_trip), 6) tip_pct,
               round(sum(f.trip_distance) FILTER (NOT f.is_outlier_trip)
                     / (sum(f.trip_duration_sec) FILTER (NOT f.is_outlier_trip) / 3600.0), 4) mph,
               sum(f.trip_count) trips
        FROM fact f JOIN dim_rate r USING (RateCode_Key) JOIN dim_pay p USING (Payment_Type_Key)
        GROUP BY 1 ORDER BY 1"""
    totals = q("""SELECT sum(trip_count), sum(passenger_count), round(sum(total_amount), 2),
                         round(sum(tip_amount) FILTER (Payment_Type_Key = 2 AND NOT is_outlier_trip)
                               / sum(fare_amount) FILTER (Payment_Type_Key = 2 AND NOT is_outlier_trip), 6)
                  FROM fact""")[0]
    return {
        "tong": {"so_chuyen": totals[0], "so_khach": totals[1], "doanh_thu": float(totals[2]),
                 "pct_tip_the": float(totals[3])},
        "theo_thang": [{"ym": r[0], "so_chuyen": r[1], "doanh_thu": float(r[2]), "dt_moi_chuyen": float(r[3])}
                       for r in q(month)],
        "theo_loai_gia": [{"loai_gia": r[0], "pct_tip_the": None if r[1] is None else float(r[1]),
                           "toc_do_mph": None if r[2] is None else float(r[2]), "so_chuyen": r[3]}
                          for r in q(rate)],
        "theo_quan_2024_06": [{"quan": r[0], "doanh_thu": float(r[1])} for r in q("""
            SELECT l.Borough_Name, round(sum(f.total_amount), 2) FROM fact f
            JOIN dim_loc l ON l.Location_Key = f.PU_Location_Key
            WHERE f.Pickup_Date_Key BETWEEN 20240601 AND 20240630 GROUP BY 1 ORDER BY 2 DESC""")],
    }


def main():
    ap = argparse.ArgumentParser()
    default_dds = REPO / "warehouse" / ("dds_export" if (REPO / "warehouse/dds_export/Fact_TaxiTrip.parquet").exists()
                                        else "dds_local")
    ap.add_argument("--dds", type=Path, default=default_dds)
    ap.add_argument("--out", type=Path, default=REPO / "warehouse" / "olap")
    args = ap.parse_args()
    dds, out = args.dds.resolve(), args.out.resolve()
    tmp = out.parent / "olap_tmp"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    tmp.mkdir(exist_ok=True)
    print(f"DDS: {dds}\nOLAP: {out}")

    t0 = time.time()
    con = duckdb.connect(config={"memory_limit": "3GB", "temp_directory": str(tmp),
                                 "preserve_insertion_order": False})
    con.execute("LOAD spatial")
    con.execute(f"""CREATE VIEW fact AS SELECT *, NOT is_outlier_trip AND NOT is_negative_amount AS hl
                    FROM read_parquet('{(dds / 'Fact_TaxiTrip.parquet').as_posix()}')""")
    con.execute(f"CREATE VIEW dim_rate AS SELECT * FROM read_parquet('{(dds / 'Dim_RateCode.parquet').as_posix()}')")
    con.execute(f"CREATE VIEW dim_pay AS SELECT * FROM read_parquet('{(dds / 'Dim_PaymentType.parquet').as_posix()}')")
    con.execute(f"CREATE VIEW dim_loc AS SELECT * FROM read_parquet('{(dds / 'Dim_Location.parquet').as_posix()}')")

    rows = {}
    for table, sql in DIM_SQL.items():
        rows[table] = copy(con, sql.format(dds=dds.as_posix()), out / f"{table}.parquet")
    for table, sql in CUBOIDS.items():
        t1 = time.time()
        rows[table] = copy(con, sql, out / f"{table}.parquet")
        print(f"  {table}: {rows[table]:,} dòng ({time.time() - t1:.0f}s)", flush=True)
    rows["Dim_Tuyen"] = copy(con, DIM_TUYEN_SQL.format(out=out.as_posix()), out / "Dim_Tuyen.parquet")
    rows["taxi_zones.topojson"] = write_topojson(dds / "taxi_zones.topojson", out / "taxi_zones.topojson")

    # Đối soát: mọi cuboid cộng lại phải bằng Fact
    fact_trips, fact_rev = con.execute(
        "SELECT sum(trip_count), round(sum(total_amount), 2) FROM fact").fetchone()
    ok = fact_trips == TOTAL_TRIPS
    print(f"\nFact: {fact_trips:,} chuyến, doanh thu {fact_rev:,.2f}  "
          f"({'PASS' if ok else 'FAIL'} so với {TOTAL_TRIPS:,})")
    for table in CUBOIDS:
        rev_col = "sum(total_amount)" if table != "Agg_Tra_Gio" else "NULL"
        trips, rev = con.execute(f"SELECT sum(trip_count), {rev_col} "
                                 f"FROM read_parquet('{(out / f'{table}.parquet').as_posix()}')").fetchone()
        good = trips == fact_trips and (rev is None or abs(float(rev) - float(fact_rev)) < 1)
        ok &= good
        rev_txt = "" if rev is None else f", doanh thu {float(rev):,.2f}"
        print(f"  {table:12s} {trips:,} chuyến{rev_txt}  {'PASS' if good else 'FAIL'}")

    (out / "_dap_an.json").write_text(json.dumps(answer_key(con), ensure_ascii=False, indent=1,
                                                  default=str), encoding="utf-8")
    con.close()
    shutil.rmtree(tmp, ignore_errors=True)
    sizes = {p.name: round(p.stat().st_size / 2**20, 1) for p in sorted(out.iterdir())}
    print("\nSố dòng:", json.dumps(rows, ensure_ascii=False))
    print("Dung lượng (MB):", json.dumps(sizes, ensure_ascii=False))
    print(f"Xong sau {(time.time() - t0) / 60:.1f} phút")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
