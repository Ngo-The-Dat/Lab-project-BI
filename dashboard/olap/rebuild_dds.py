"""Dựng lại DDS trên máy cá nhân, không cần Docker/Mage.

Dùng nguyên câu SQL của pipeline etl_taxi:
  - TRANSFORM_SQL      (lab_project_bi/custom/trip_to_stage.py)
  - INSERT_FACT_SQL    (lab_project_bi/custom/stage_to_dds_fact.py)
  - UPSERT_LOCATION_SQL(lab_project_bi/custom/stage_to_dds_dim.py)
  - sql/create_stage.sql, sql/create_dds.sql, sql/seed_dds_dimensions.sql

Khác bản chạy trong Mage ở hai điểm, dữ liệu ra không đổi:
  1. Fact_TaxiTrip tạo lại không có PRIMARY KEY / FOREIGN KEY (nạp nhanh, ít RAM).
  2. Ranh giới zone đọc bằng extension spatial của DuckDB (ST_Read, ST_Transform
     EPSG:2263 -> EPSG:4326) thay cho geopandas.

Kết quả: warehouse/dds_local/ cùng định dạng với warehouse/dds_export/ của
export_dds.py (8 file Parquet + taxi_zones.topojson).

Chạy:  python dashboard/olap/rebuild_dds.py
"""
import json
import os
import re
import shutil
import sys
import time
import types
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[2]
os.environ["USER_CODE_PATH"] = str(REPO)
sys.path.insert(0, str(REPO))

# Block Mage có dòng "from mage_ai... import custom" khi chạy ngoài Mage:
# giả lập decorator để import được các hằng SQL.
for name in ("mage_ai", "mage_ai.data_preparation", "mage_ai.data_preparation.decorators"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["mage_ai.data_preparation.decorators"].custom = lambda f: f

from lab_project_bi.custom.stage_to_dds_dim import UPSERT_LOCATION_SQL  # noqa: E402
from lab_project_bi.custom.stage_to_dds_fact import INSERT_FACT_SQL  # noqa: E402
from lab_project_bi.custom.trip_to_stage import TRANSFORM_SQL  # noqa: E402

SQL_DIR = REPO / "sql"
DATASET = REPO / "dataset"
TRIP_DIR = DATASET / "Yellow Taxi Trip Record Data"
OUT_DIR = REPO / "warehouse" / "dds_local"
BUILD_DIR = REPO / "warehouse" / "dds_local_build"
TABLES = ("Dim_Date", "Dim_Time", "Dim_Location", "Dim_Vendor",
          "Dim_RateCode", "Dim_PaymentType", "Dim_TripProfile", "Fact_TaxiTrip")
SIMPLIFY_DEGREES = 0.0001          # giống export_dds.py

# Số liệu lượt chạy chính thức của nhóm (implementation-plan.md mục 12)
EXPECTED = {
    "parquet": 89_892_322, "stage": 89_892_263, "fact": 89_892_258,
    "outlier": 3_056_557, "negative": 3_587_478, "flex": 15_703_126,
    "key_minus_1": 0, "dim_location": 266,
}


def fact_ddl_without_constraints():
    """Lấy khối CREATE TABLE Fact_TaxiTrip trong create_dds.sql, bỏ PK và REFERENCES."""
    text = (SQL_DIR / "create_dds.sql").read_text(encoding="utf-8")
    block = re.search(r"CREATE TABLE IF NOT EXISTS Fact_TaxiTrip \(.*?\n\);", text, re.S).group(0)
    block = re.sub(r"\s+PRIMARY KEY", "", block)
    block = re.sub(r"\s+REFERENCES \w+ \(\w+\)", "", block)
    return block.replace("IF NOT EXISTS ", "")


def connect(path):
    return duckdb.connect(str(path), config={
        "memory_limit": os.environ.get("DDS_MEMORY_LIMIT", "3GB"),
        "temp_directory": str(BUILD_DIR / "tmp"),
        "preserve_insertion_order": False,
    })


def build_dimensions(con):
    con.execute((SQL_DIR / "create_stage.sql").read_text(encoding="utf-8"))
    con.execute("USE dds")
    con.execute((SQL_DIR / "create_dds.sql").read_text(encoding="utf-8"))
    con.execute("DROP TABLE Fact_TaxiTrip")
    con.execute(fact_ddl_without_constraints())
    con.execute((SQL_DIR / "seed_dds_dimensions.sql").read_text(encoding="utf-8"))
    con.execute("USE taxi_stage")

    lookup = DATASET / "taxi+_zone_lookup.csv"
    con.execute("""
        INSERT INTO stage.stg_taxi_zone_lookup (LocationID, Borough, Zone, service_zone, source_file)
        SELECT CAST(LocationID AS INTEGER), Borough, Zone, service_zone, 'taxi+_zone_lookup.csv'
        FROM read_csv(?, header = true, all_varchar = true)
    """, [str(lookup)])
    shp = DATASET / "taxi_zones" / "taxi_zones.shp"
    con.execute("""
        INSERT INTO stage.stg_taxi_zone_boundary (LocationID, zone, borough, geometry_wkt, source_file)
        SELECT CAST(LocationID AS INTEGER), zone, borough,
               ST_AsText(ST_Transform(geom, 'EPSG:2263', 'EPSG:4326', always_xy := true)),
               'taxi_zones/taxi_zones.shp'
        FROM ST_Read(?)
    """, [str(shp)])
    con.execute("BEGIN")
    con.execute(UPSERT_LOCATION_SQL)
    con.execute("COMMIT")


def load_trips(con):
    files = sorted(TRIP_DIR.glob("*/*.parquet"))
    counts = {"parquet": 0, "stage": 0, "fact": 0}
    for path in files:
        t0 = time.time()
        source_file = path.relative_to(DATASET).as_posix()
        columns = {r[0].lower() for r in con.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]).fetchall()}
        cbd = "cbd_congestion_fee" if "cbd_congestion_fee" in columns else "0.0"
        total = con.execute("SELECT count(*) FROM read_parquet(?)", [str(path)]).fetchone()[0]
        stage_rows = con.execute(TRANSFORM_SQL.format(cbd=cbd), [str(path), source_file]).fetchone()[0]
        fact_rows = con.execute(INSERT_FACT_SQL, [source_file]).fetchone()[0]
        con.execute("DELETE FROM stage.stg_yellow_taxi_trips WHERE source_file = ?", [source_file])
        counts["parquet"] += total
        counts["stage"] += stage_rows
        counts["fact"] += fact_rows
        print(f"  {path.name}: parquet {total:,} | stage {stage_rows:,} | fact {fact_rows:,}"
              f" | {time.time() - t0:.0f}s", flush=True)
    return counts


def export(con):
    shutil.rmtree(OUT_DIR, ignore_errors=True)
    OUT_DIR.mkdir(parents=True)
    rows = {}
    for table in TABLES:
        exclude = "EXCLUDE (Source_File, Trip_Fact_Key)" if table == "Fact_TaxiTrip" else ""
        target = OUT_DIR / f"{table}.parquet"
        con.execute(f"COPY (SELECT * {exclude} FROM dds.main.{table}) "
                    f"TO '{target.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        rows[table] = con.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0]
    rows["taxi_zones.topojson"] = export_topojson(con, OUT_DIR / "taxi_zones.topojson")
    return rows


def export_topojson(con, path):
    """Cùng cấu trúc với export_dds.to_topojson: mỗi vòng là một arc, object 'taxi_zones'."""
    records = con.execute(f"""
        SELECT LocationID, Zone_Name, Borough_Name, Service_Zone,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(ST_GeomFromText(Geometry_Polygon),
                                                        {SIMPLIFY_DEGREES}))
        FROM dds.main.Dim_Location
        WHERE Geometry_Polygon IS NOT NULL
        ORDER BY LocationID
    """).fetchall()
    arcs, geometries = [], []

    def add_polygon(rings):
        out = []
        for ring in rings:
            arcs.append([[round(x, 6), round(y, 6)] for x, y in ring])
            out.append([len(arcs) - 1])
        return out

    for location_id, zone, borough, service_zone, geojson in records:
        geom = json.loads(geojson)
        props = {"LocationID": location_id, "Zone": zone,
                 "Borough": borough, "Service_Zone": service_zone}
        if geom["type"] == "Polygon":
            geometries.append({"type": "Polygon", "arcs": add_polygon(geom["coordinates"]),
                               "properties": props})
        elif geom["type"] == "MultiPolygon":
            geometries.append({"type": "MultiPolygon",
                               "arcs": [add_polygon(p) for p in geom["coordinates"]],
                               "properties": props})
        else:
            raise ValueError(f"Hình học không hỗ trợ: {geom['type']}")
    topo = {"type": "Topology",
            "objects": {"taxi_zones": {"type": "GeometryCollection", "geometries": geometries}},
            "arcs": arcs}
    path.write_text(json.dumps(topo, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(geometries)


def reconcile(con, counts, rows):
    flags = con.execute("""
        SELECT count(*) FILTER (is_outlier_trip), count(*) FILTER (is_negative_amount),
               count(*) FILTER (is_flex_fare),
               count(*) FILTER (Pickup_Date_Key = -1 OR Dropoff_Date_Key = -1
                   OR PU_Location_Key = -1 OR DO_Location_Key = -1 OR Vendor_Key = -1
                   OR RateCode_Key = -1 OR Payment_Type_Key = -1)
        FROM dds.main.Fact_TaxiTrip
    """).fetchone()
    actual = {**counts, "outlier": flags[0], "negative": flags[1], "flex": flags[2],
              "key_minus_1": flags[3], "dim_location": rows["Dim_Location"]}
    ok = True
    print("\nĐối soát với lượt chạy chính thức của nhóm:")
    for key, expected in EXPECTED.items():
        status = "PASS" if actual[key] == expected else "FAIL"
        ok &= status == "PASS"
        print(f"  {key:13s} {actual[key]:>14,}  (nhóm: {expected:,})  {status}")
    return ok


def main():
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    (BUILD_DIR / "tmp").mkdir(parents=True)
    t0 = time.time()
    # Cùng tên file với pipeline: catalog taxi_stage (schema stage) + dds gắn kèm
    con = connect(BUILD_DIR / "taxi_stage.duckdb")
    con.execute("LOAD spatial")
    con.execute(f"ATTACH '{(BUILD_DIR / 'taxi_dds.duckdb').as_posix()}' AS dds")
    build_dimensions(con)
    counts = load_trips(con)
    rows = export(con)
    print("\nSố dòng đã xuất:", json.dumps(rows, ensure_ascii=False))
    ok = reconcile(con, counts, rows)
    con.close()
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    print(f"\nXong sau {(time.time() - t0) / 60:.1f} phút -> {OUT_DIR}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
