"""Tầng OLAP tính sẵn cho dashboard Power BI.

Đọc DDS dạng Parquet (warehouse/dds_export của nhóm, hoặc warehouse/dds_local do
rebuild_dds.py dựng lại), rồi ghi ra warehouse/olap/:

  Cuboid (bảng tổng hợp, mỗi bảng là một grouping set của Fact_TaxiTrip):
    Agg_Daily     ngày đón × zone đón × hãng × thanh toán × loại giá × hồ sơ chuyến × 2 cờ
    Agg_Pickup_Hour  ngày đón × giờ đón × zone đón × hãng
    Agg_Dropoff_Hour  ngày trả × giờ trả × zone trả
    Agg_Route_Month    tháng đón × zone đón × zone trả × hãng
  Dimension: các Dim của DDS (giữ nguyên cột) cộng thuộc tính hiển thị tiếng Việt,
    Dim_Location có thêm diện tích (km²), Dim_Route là chiều tuyến suy ra từ Agg_Route_Month.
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
    "Agg_Daily": f"""
        SELECT Pickup_Date_Key, PU_Location_Key, Vendor_Key, Payment_Type_Key,
               RateCode_Key, Trip_Profile_Key, is_outlier_trip, is_negative_amount,
               CAST(sum(trip_count) AS BIGINT)        AS trip_count,
               CAST(sum(passenger_count) AS BIGINT)   AS passenger_count,
               CAST(round(sum(trip_distance), 2) AS DECIMAL(18,2)) AS trip_distance,
               CAST(sum(trip_duration_sec) AS BIGINT) AS trip_duration_sec,
               {', '.join(money(c, c) for c in MONEY)}
        FROM fact GROUP BY ALL""",
    "Agg_Pickup_Hour": f"""
        SELECT Pickup_Date_Key, Pickup_Time_Key, PU_Location_Key, Vendor_Key,
               CAST(sum(trip_count) AS BIGINT)      AS trip_count,
               CAST(sum(passenger_count) AS BIGINT) AS passenger_count,
               {money('total_amount', 'total_amount')},
               CAST(count(*) FILTER (hl) AS BIGINT) AS trip_count_valid,
               {money('total_amount) FILTER (hl', 'total_amount_valid')},
               CAST(count(*) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_count_nonoutlier,
               CAST(round(sum(trip_distance) FILTER (NOT is_outlier_trip), 2) AS DECIMAL(18,2)) AS trip_distance_nonoutlier,
               CAST(sum(trip_duration_sec) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_duration_nonoutlier
        FROM fact GROUP BY ALL""",
    "Agg_Dropoff_Hour": """
        SELECT Dropoff_Date_Key, Dropoff_Time_Key, DO_Location_Key,
               CAST(sum(trip_count) AS BIGINT)      AS trip_count,
               CAST(sum(passenger_count) AS BIGINT) AS passenger_count
        FROM fact GROUP BY ALL""",
    "Agg_Route_Month": f"""
        SELECT CASE WHEN Pickup_Date_Key = -1 THEN -1
                    ELSE Pickup_Date_Key // 100 * 100 + 1 END AS Pickup_Month_Key,
               PU_Location_Key, DO_Location_Key,
               PU_Location_Key * 1000 + DO_Location_Key        AS Route_Key,
               Vendor_Key,
               CAST(sum(trip_count) AS BIGINT) AS trip_count,
               {money('total_amount', 'total_amount')},
               CAST(count(*) FILTER (hl) AS BIGINT) AS trip_count_valid,
               {money('total_amount) FILTER (hl', 'total_amount_valid')},
               CAST(count(*) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_count_nonoutlier,
               CAST(round(sum(trip_distance) FILTER (NOT is_outlier_trip), 2) AS DECIMAL(18,2)) AS trip_distance_nonoutlier,
               CAST(sum(trip_duration_sec) FILTER (NOT is_outlier_trip) AS BIGINT) AS trip_duration_nonoutlier
        FROM fact GROUP BY ALL""",
}

DIM_SQL = {
    "Dim_Date": """
        SELECT *,
            CASE WHEN Is_Weekend = 'Weekend' THEN 2 ELSE 1 END AS Is_Weekend_Sort,
            strftime(Full_Date, '%Y-%m')                       AS Year_Month,
            Year * 100 + Month_Num                             AS YearMonth,
            Date_Key // 100 * 100 + 1                          AS Month_Start_Key
        FROM read_parquet('{dds}/Dim_Date.parquet')
        WHERE Date_Key <> -1""",
    "Dim_Time": """
        SELECT *,
            CASE Time_Of_Day_Bucket WHEN 'Morning' THEN 1 WHEN 'Afternoon' THEN 2
                 WHEN 'Evening' THEN 3 WHEN 'Night' THEN 4 ELSE 5 END AS Time_Of_Day_Sort
        FROM read_parquet('{dds}/Dim_Time.parquet')
        WHERE Time_Key <> -1""",
    "Dim_Location": """
        WITH l AS (SELECT * EXCLUDE (Geometry_Polygon),
                          Geometry_Polygon IS NOT NULL AS Has_Polygon,
                          CASE WHEN Geometry_Polygon IS NULL THEN NULL ELSE
                               round(ST_Area(ST_Transform(ST_GeomFromText(Geometry_Polygon),
                                     'EPSG:4326', 'EPSG:2263', always_xy := true)) * 0.09290304 / 1e6, 4)
                          END AS Area_km2
                   FROM read_parquet('{dds}/Dim_Location.parquet'))
        SELECT *,
            CASE WHEN count(*) OVER (PARTITION BY Zone_Name) > 1
                 THEN Zone_Name || ' (' || LocationID || ')' ELSE Zone_Name END AS Zone_Label,
            CAST(LocationID AS VARCHAR)                                      AS Map_ID
        FROM l""",
    "Dim_Vendor": """
        SELECT *,
            CASE WHEN VendorID IS NULL THEN 'Unknown' WHEN VendorID IN (1, 2) THEN Vendor_Name
                 ELSE 'Other' END                               AS Vendor_Group,
            CASE VendorID WHEN 1 THEN 1 WHEN 2 THEN 2 ELSE 3 END AS Vendor_Group_Sort
        FROM read_parquet('{dds}/Dim_Vendor.parquet')""",
    # Giá trị DDS là tiếng Việt: dịch sang tiếng Anh theo mã (không đổi DDS của nhóm).
    "Dim_RateCode": """
        SELECT * REPLACE (CASE RatecodeID WHEN 1 THEN 'Standard rate' WHEN 2 THEN 'JFK'
                 WHEN 3 THEN 'Newark' WHEN 4 THEN 'Nassau or Westchester'
                 WHEN 5 THEN 'Negotiated fare' WHEN 6 THEN 'Group ride'
                 WHEN 99 THEN 'Null/unknown' ELSE 'Invalid code' END AS RateCode_Name)
        FROM read_parquet('{dds}/Dim_RateCode.parquet')""",
    "Dim_PaymentType": """
        SELECT * REPLACE (CASE payment_type WHEN 0 THEN 'Flex Fare' WHEN 1 THEN 'Credit card'
                 WHEN 2 THEN 'Cash' WHEN 3 THEN 'No charge' WHEN 4 THEN 'Dispute'
                 WHEN 5 THEN 'Unknown' WHEN 6 THEN 'Voided trip' ELSE 'Missing' END
                 AS Payment_Type_Name),
            CASE WHEN payment_type IS NULL THEN 'Unknown' WHEN payment_type = 1 THEN 'Credit card'
                 WHEN payment_type = 2 THEN 'Cash' WHEN payment_type = 0 THEN 'Flex Fare'
                 ELSE 'Other' END                                AS Payment_Group,
            CASE payment_type WHEN 1 THEN 1 WHEN 2 THEN 2 WHEN 0 THEN 3 ELSE 4 END AS Payment_Group_Sort
        FROM read_parquet('{dds}/Dim_PaymentType.parquet')""",
    "Dim_TripProfile": """
        SELECT * REPLACE (
            CASE Passenger_Group_Code WHEN 1 THEN 'Solo (1)' WHEN 2 THEN '2–4'
                 WHEN 3 THEN '5+' ELSE 'Unknown (0)' END AS Passenger_Group,
            CASE Distance_Band_Code WHEN 1 THEN 'Under 2 mi' WHEN 2 THEN '2–5 mi'
                 WHEN 3 THEN '5–10 mi' WHEN 4 THEN 'Over 10 mi' ELSE '0 mi' END AS Distance_Band)
        FROM read_parquet('{dds}/Dim_TripProfile.parquet')""",
}

DIM_ROUTE_SQL = """
    SELECT DISTINCT t.Route_Key, t.PU_Location_Key, t.DO_Location_Key,
        pu.Zone_Label || ' → ' || dl.Zone_Label  AS Route,
        pu.Zone_Label AS PU_Zone, dl.Zone_Label AS DO_Zone,
        pu.Borough_Name AS PU_Borough, dl.Borough_Name AS DO_Borough,
        CASE WHEN t.PU_Location_Key = t.DO_Location_Key THEN 'Same zone'
             WHEN pu.Borough_Name = dl.Borough_Name THEN 'Same borough'
             ELSE 'Cross-borough' END AS Route_Type
    FROM read_parquet('{out}/Agg_Route_Month.parquet') t
    JOIN read_parquet('{out}/Dim_Location.parquet') pu ON pu.Location_Key = t.PU_Location_Key
    JOIN read_parquet('{out}/Dim_Location.parquet') dl ON dl.Location_Key = t.DO_Location_Key
"""


def copy(con, sql, target):
    con.execute(f"COPY ({sql}) TO '{target.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    return con.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0]


def write_topojson(src, target):
    """Thêm id = LocationID dạng chuỗi để Shape Map khớp với cột Map_ID."""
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
    rows["Dim_Route"] = copy(con, DIM_ROUTE_SQL.format(out=out.as_posix()), out / "Dim_Route.parquet")
    rows["taxi_zones.topojson"] = write_topojson(dds / "taxi_zones.topojson", out / "taxi_zones.topojson")

    # Đối soát: mọi cuboid cộng lại phải bằng Fact
    fact_trips, fact_rev = con.execute(
        "SELECT sum(trip_count), round(sum(total_amount), 2) FROM fact").fetchone()
    ok = fact_trips == TOTAL_TRIPS
    print(f"\nFact: {fact_trips:,} chuyến, doanh thu {fact_rev:,.2f}  "
          f"({'PASS' if ok else 'FAIL'} so với {TOTAL_TRIPS:,})")
    for table in CUBOIDS:
        rev_col = "sum(total_amount)" if table != "Agg_Dropoff_Hour" else "NULL"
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
