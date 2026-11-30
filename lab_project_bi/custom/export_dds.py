import json
import shutil
from datetime import datetime, timezone

import pandas as pd
from shapely import wkt
from shapely.geometry import MultiPolygon, Polygon

from lab_project_bi.utils.etl import WAREHOUSE_DIR, attach_dds, connect

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

EXPORT_DIR = WAREHOUSE_DIR / "dds_export"
TABLES = (
    "Dim_Date", "Dim_Time", "Dim_Location", "Dim_Vendor",
    "Dim_RateCode", "Dim_PaymentType", "Dim_TripProfile", "Fact_TaxiTrip",
)
# Source_File chỉ phục vụ nạp lại trong ETL, không bàn giao (mục 9).
EXCLUDE = {"Fact_TaxiTrip": "EXCLUDE (Source_File)"}
# Đơn giản hóa ranh giới cho bản đồ: ~0.0001 độ ≈ 10 m, giảm dung lượng TopoJSON.
SIMPLIFY_DEGREES = 0.0001


# ---------------------------------------------------------------------------
# TopoJSON (Shape Map của Power BI chỉ nhận TopoJSON)
# Viết trực tiếp, không cần thư viện topojson: mỗi vòng (ring) là một arc riêng,
# không gộp cạnh chung giữa các zone — đúng định dạng, file chỉ lớn hơn chút.
# ---------------------------------------------------------------------------
def _ring_coords(ring):
    return [[round(x, 6), round(y, 6)] for x, y in ring.coords]


def to_topojson(features, object_name="taxi_zones"):
    """features: list (geometry shapely, properties dict) -> dict TopoJSON."""
    arcs, geometries = [], []

    def add_polygon(poly):
        rings = []
        for ring in (poly.exterior, *poly.interiors):
            arcs.append(_ring_coords(ring))
            rings.append([len(arcs) - 1])
        return rings

    for geom, props in features:
        if isinstance(geom, Polygon):
            geometries.append({"type": "Polygon", "arcs": add_polygon(geom), "properties": props})
        elif isinstance(geom, MultiPolygon):
            geometries.append({"type": "MultiPolygon",
                               "arcs": [add_polygon(p) for p in geom.geoms], "properties": props})
        else:
            raise ValueError(f"Hình học không hỗ trợ: {geom.geom_type}")

    return {
        "type": "Topology",
        "objects": {object_name: {"type": "GeometryCollection", "geometries": geometries}},
        "arcs": arcs,
    }


def export_topojson(con, path):
    rows = con.execute("""
        SELECT LocationID, Zone_Name, Borough_Name, Service_Zone, Geometry_Polygon
        FROM dds.Dim_Location
        WHERE Geometry_Polygon IS NOT NULL
        ORDER BY LocationID
    """).fetchall()
    features = []
    for location_id, zone, borough, service_zone, geometry in rows:
        geom = wkt.loads(geometry).simplify(SIMPLIFY_DEGREES, preserve_topology=True)
        features.append((geom, {
            "LocationID": location_id, "Zone": zone,
            "Borough": borough, "Service_Zone": service_zone,
        }))
    path.write_text(json.dumps(to_topojson(features), ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    return len(features)


# ---------------------------------------------------------------------------
# README cho người làm dashboard
# ---------------------------------------------------------------------------
README_NOTES = """
## Quan hệ (Star Schema)

| Cột trên Fact_TaxiTrip | Nối tới |
| :--- | :--- |
| Pickup_Date_Key, Dropoff_Date_Key | Dim_Date.Date_Key (YYYYMMDD) |
| Pickup_Time_Key, Dropoff_Time_Key | Dim_Time.Time_Key (giờ 0–23) |
| PU_Location_Key, DO_Location_Key | Dim_Location.Location_Key |
| Vendor_Key | Dim_Vendor.Vendor_Key |
| RateCode_Key | Dim_RateCode.RateCode_Key |
| Payment_Type_Key | Dim_PaymentType.Payment_Type_Key |
| Trip_Profile_Key | Dim_TripProfile.Trip_Profile_Key |

Date, Time và Location **đóng hai vai** (đón / trả). Trong Power BI chỉ một quan hệ
được active; quan hệ còn lại để inactive và dùng `USERELATIONSHIP` trong measure,
hoặc nạp bảng Dim hai lần (ví dụ Dim_Date_Pickup, Dim_Date_Dropoff).

## Lưu ý khi dùng

- **Dòng -1 (Unknown)** có ở mọi Dim trừ Dim_TripProfile: khóa không tra được.
  `Dim_Date` có dòng -1 với `Full_Date` rỗng: **lọc dòng này** trước khi *Mark as date table*.
- **Dim_Time:** *Sort by column* `Time_Of_Day_Bucket` theo `Time_Of_Day_Sort`.
- **Dim_Location:** `Zone_Name` **không duy nhất**: Corona là 56 và 57; Governor's Island/Ellis
  Island/Liberty Island là 103, 104, 105. Nhóm theo `Location_Key` (hoặc `LocationID`), đừng
  nhóm theo tên, nếu không các zone này bị gộp. Mã 264 (Unknown) và 265 (Outside of NYC)
  không có ranh giới.
  Bản đồ dùng `taxi_zones.topojson` (WGS84; thuộc tính `LocationID` nối với
  `Dim_Location.LocationID`, object `taxi_zones`). Cột `Geometry_Polygon` (WKT) chỉ để tham khảo.
- **Vendor:** đề bài chỉ nêu CMT (1) và Curb/VTS (2). Gợi ý gộp Myle (6) và Helix (7)
  thành "Other" (khoảng 0,63% số chuyến) trong Power BI.
- **Cờ chất lượng** (không xóa chuyến, chỉ gắn cờ):
  - `is_outlier_trip`: dropoff ≤ pickup, thời lượng < 1 phút hoặc > 24 giờ,
    quãng đường ≤ 0 hoặc > 100 dặm, tốc độ > 80 mph. Nên loại khi tính tốc độ, thời lượng, % tip.
  - `is_negative_amount`: `fare_amount` hoặc `total_amount` âm (hoàn tiền, điều chỉnh).
  - `is_flex_fare`: `payment_type = 0` (Flex Fare, giá trọn gói).
- **Chuyến Flex Fare** có `passenger_count`, `congestion_surcharge`, `airport_fee`,
  `store_and_fwd_flag` rỗng (NULL) vì giá trọn gói không tách phí; SUM bỏ qua NULL.
  `RatecodeID` rỗng được xếp vào mã 99 (Dim_RateCode khóa 7).
- **Thời lượng:** `trip_duration_sec` tính bằng **giây**.
- **% tip** nên là measure DAX: tổng `tip_amount` / tổng `fare_amount`, chỉ với
  `payment_type = 1` (thẻ — tip tiền mặt không được ghi) và loại `is_outlier_trip`;
  không lấy trung bình các tỉ lệ từng chuyến.
- **Doanh thu:** `cbd_congestion_fee` = 0 cho năm 2024 (phí bắt đầu 05/01/2025).
"""


def write_readme(path, counts, zones):
    lines = [
        "# DDS bàn giao — NYC Yellow Taxi 2024–2025",
        "",
        f"Xuất lúc {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} từ `warehouse/taxi_dds.duckdb`, "
        "sau khi `validate_etl` PASS.",
        "",
        "## Tệp và số dòng (đối chiếu sau khi nạp vào Power BI)",
        "",
        "| Tệp | Số dòng |",
        "| :--- | ---: |",
        *[f"| {table}.parquet | {n:,} |" for table, n in counts.items()],
        f"| taxi_zones.topojson | {zones} zone |",
        README_NOTES,
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


@custom
def export_dds(*args, **kwargs):
    """Phần 4 — bàn giao DDS cho nhóm dashboard (implementation-plan.md mục 9).

    Chạy sau validate_etl (Mage không chạy block này nếu đối soát FAIL).
    Xóa và tạo lại warehouse/dds_export/ để không lẫn tệp cũ.
    """
    shutil.rmtree(EXPORT_DIR, ignore_errors=True)
    EXPORT_DIR.mkdir(parents=True)

    counts = {}
    with connect() as con:
        attach_dds(con)
        for table in TABLES:
            target = EXPORT_DIR / f"{table}.parquet"
            con.execute(f"""
                COPY (SELECT * {EXCLUDE.get(table, '')} FROM dds.main.{table})
                TO '{target}' (FORMAT parquet, COMPRESSION zstd)
            """)
            counts[table] = con.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0]
        zones = export_topojson(con, EXPORT_DIR / "taxi_zones.topojson")

    write_readme(EXPORT_DIR / "README.md", counts, zones)

    return pd.DataFrame(
        [(f"{t}.parquet", n) for t, n in counts.items()]
        + [("taxi_zones.topojson", zones), ("README.md", None)],
        columns=["tep", "so_dong"],
    ).astype({"so_dong": "Int64"})
