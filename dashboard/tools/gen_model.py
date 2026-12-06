"""Sinh semantic model (TMDL) cho dashboard NYC Yellow Taxi.

Ghi vào dashboard/NYC_Yellow_Taxi_Dashboard.SemanticModel/. Chạy lại an toàn:
thư mục definition/ được xóa và tạo lại mỗi lần.

  python dashboard/tools/gen_model.py [--data-folder <thư mục warehouse/olap>]
"""
import argparse
import json
import shutil
import uuid
from pathlib import Path

DASH = Path(__file__).resolve().parents[1]
REPO = DASH.parent
NAME = "NYC_Yellow_Taxi_Dashboard"
SM = DASH / f"{NAME}.SemanticModel"
T = "\t"


def q(name):
    """Tên TMDL: đặt trong nháy đơn nếu có ký tự ngoài [A-Za-z0-9_]."""
    if name.replace("_", "").isascii() and name.replace("_", "").isalnum():
        return name
    return "'" + name.replace("'", "''") + "'"


def guid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"nyc-taxi-dashboard/{seed}"))


# ---------------------------------------------------------------------------
# Bảng: (tên cột, kiểu, nguồn, thuộc tính bổ sung)
# ---------------------------------------------------------------------------
INT, STR, DEC, BOOL, DATE, DBL = "int64", "string", "decimal", "boolean", "dateTime", "double"
M_TYPES = {INT: "Int64.Type", STR: "type text", DEC: "Currency.Type", BOOL: "type logical",
           DATE: "type date", DBL: "type number"}


def col(name, dtype, source=None, hidden=False, sort_by=None, fmt=None, key=False,
        summarize="none", category=None, description=None, expr=None):
    """expr != None: calculated column (DAX), không đọc từ Parquet."""
    return dict(name=name, dtype=dtype, source=source or name, hidden=hidden, sort_by=sort_by,
                fmt=fmt, key=key, summarize=summarize, category=category, description=description,
                expr=expr)


def keys(*names):
    return [col(n, INT, hidden=True) for n in names]


def amounts(*names):
    return [col(n, DEC, hidden=True, fmt="#,0.00", summarize="sum") for n in names]


def counts(*names):
    return [col(n, INT, hidden=True, fmt="#,0", summarize="sum") for n in names]


MONEY = ["fare_amount", "extra", "mta_tax", "tip_amount", "tolls_amount", "improvement_surcharge",
         "congestion_surcharge", "airport_fee", "cbd_congestion_fee", "total_amount"]

TABLES = {
    # ---------------- Dimension (DDS + thuộc tính hiển thị) ----------------
    "Dim_Date": dict(
        description="Chiều ngày (đóng vai ngày đón / ngày trả tuỳ cuboid). Đã bỏ dòng -1 để đánh dấu Date table.",
        data_category="Time",
        columns=[
            col("Date_Key", INT, hidden=True),
            col("Ngày", DATE, "Full_Date", fmt="dd/MM/yyyy", key=True),
            col("Day_Of_Month", INT, hidden=True),
            col("Day_Of_Week_Num", INT, hidden=True),
            col("Day_Of_Week_Name", STR, hidden=True, sort_by="Day_Of_Week_Num"),
            col("Is_Weekend", STR, hidden=True),
            col("Month_Num", INT, hidden=True),
            col("Month_Name", STR, hidden=True, sort_by="Month_Num"),
            col("Quarter_Num", INT, hidden=True),
            col("Quarter_Name", STR, hidden=True, sort_by="Quarter_Num"),
            col("Năm", INT, "Year", fmt="0"),
            col("Tháng", STR, sort_by="Month_Num"),
            col("Quý", STR, sort_by="Quarter_Num"),
            col("Thứ", STR, sort_by="Day_Of_Week_Num"),
            col("Loại ngày", STR, sort_by="Loai_Ngay_Sort"),
            col("Loai_Ngay_Sort", INT, hidden=True),
            col("Năm-Tháng", STR, sort_by="YearMonth"),
            col("YearMonth", INT, hidden=True),
            col("Month_Start_Key", INT, hidden=True),
            col("Đầu tháng", DATE, fmt="MM/yyyy", hidden=True,
                expr="DATE ( 'Dim_Date'[Năm], 'Dim_Date'[Month_Num], 1 )"),
        ],
        hierarchies={
            "Phân cấp lịch": ["Năm", "Quý", "Tháng", "Ngày"],
            "Phân cấp tuần": ["Năm", "Loại ngày", "Thứ"],
        },
    ),
    "Dim_Time": dict(
        description="Chiều giờ 0–23 (giờ đón / giờ trả tuỳ cuboid).",
        columns=[
            col("Time_Key", INT, hidden=True),
            col("Hour_24", INT, hidden=True),
            col("Time_Of_Day_Bucket", STR, hidden=True, sort_by="Time_Of_Day_Sort"),
            col("Time_Of_Day_Sort", INT, hidden=True),
            col("Buổi", STR, sort_by="Time_Of_Day_Sort"),
            col("Giờ", STR, sort_by="Hour_24"),
        ],
        hierarchies={"Phân cấp khung giờ": ["Buổi", "Giờ"]},
    ),
    "Dim_Location": dict(
        description="Chiều khu vực (zone đón hoặc zone trả tuỳ cuboid). Area_km2 tính từ ranh giới EPSG:2263.",
        columns=[
            col("Location_Key", INT, hidden=True),
            col("LocationID", INT, hidden=True),
            col("Zone_Name", STR, hidden=True),
            col("Quận", STR, "Borough_Name"),
            col("Vùng dịch vụ", STR, "Service_Zone"),
            col("Co_Ranh_Gioi", BOOL, hidden=True),
            col("Area_km2", DBL, hidden=True, fmt="#,0.000", summarize="sum"),
            col("Tên zone", STR),
            col("Mã bản đồ", STR),
        ],
        hierarchies={
            "Phân cấp khu vực": ["Quận", "Tên zone"],
            "Phân cấp vùng dịch vụ": ["Vùng dịch vụ", "Quận", "Tên zone"],
        },
    ),
    "Dim_Vendor": dict(columns=[
        col("Vendor_Key", INT, hidden=True), col("VendorID", INT, hidden=True),
        col("Tên hãng", STR, "Vendor_Name"), col("Hãng", STR, sort_by="Hang_Sort"),
        col("Hang_Sort", INT, hidden=True)]),
    "Dim_PaymentType": dict(columns=[
        col("Payment_Type_Key", INT, hidden=True), col("payment_type", INT, hidden=True),
        col("Hình thức thanh toán", STR, "Payment_Type_Name", sort_by="Payment_Type_Key"),
        col("Nhóm thanh toán", STR, sort_by="Nhom_TT_Sort"), col("Nhom_TT_Sort", INT, hidden=True)]),
    "Dim_RateCode": dict(columns=[
        col("RateCode_Key", INT, hidden=True), col("RatecodeID", INT, hidden=True),
        col("Loại giá", STR, "RateCode_Name", sort_by="RateCode_Key")]),
    "Dim_TripProfile": dict(columns=[
        col("Trip_Profile_Key", INT, hidden=True),
        col("Passenger_Group_Code", INT, hidden=True), col("Distance_Band_Code", INT, hidden=True),
        col("Nhóm khách", STR, "Passenger_Group", sort_by="Passenger_Group_Code"),
        col("Dải quãng đường", STR, "Distance_Band", sort_by="Distance_Band_Code",
            description="Nhãn gốc của ETL là \"0 dặm (Không hợp lệ)\" cho trip_distance <= 0; "
                        "model rút gọn thành \"0 dặm\" (đổi nhãn hiển thị, không đổi dữ liệu).")],
        replace=[("Distance_Band", "0 dặm (Không hợp lệ)", "0 dặm")]),
    "Dim_Tuyen": dict(
        description="Chiều tuyến (zone đón → zone trả), suy ra từ cuboid Agg_Tuyen.",
        columns=[
            col("Route_Key", INT, hidden=True), col("PU_Location_Key", INT, hidden=True),
            col("DO_Location_Key", INT, hidden=True), col("Tuyến", STR), col("Zone đón", STR),
            col("Zone trả", STR), col("Quận đón", STR), col("Quận trả", STR), col("Loại tuyến", STR)]),
    # ---------------- Cuboid OLAP (tính sẵn bằng DuckDB) ----------------
    "Agg_Ngay": dict(
        description="Cuboid: ngày đón × zone đón × hãng × thanh toán × loại giá × hồ sơ chuyến × cờ chất lượng.",
        columns=keys("Pickup_Date_Key", "PU_Location_Key", "Vendor_Key", "Payment_Type_Key",
                     "RateCode_Key", "Trip_Profile_Key")
        + [col("is_outlier_trip", BOOL, hidden=True), col("is_negative_amount", BOOL, hidden=True)]
        + counts("trip_count", "passenger_count", "trip_duration_sec")
        + amounts("trip_distance", *MONEY)),
    "Agg_Don_Gio": dict(
        description="Cuboid: ngày đón × giờ đón × zone đón × hãng.",
        columns=keys("Pickup_Date_Key", "Pickup_Time_Key", "PU_Location_Key", "Vendor_Key")
        + counts("trip_count", "passenger_count", "trip_count_hl", "trip_count_no", "trip_duration_no")
        + amounts("total_amount", "total_amount_hl", "trip_distance_no")),
    "Agg_Tra_Gio": dict(
        description="Cuboid: ngày trả × giờ trả × zone trả.",
        columns=keys("Dropoff_Date_Key", "Dropoff_Time_Key", "DO_Location_Key")
        + counts("trip_count", "passenger_count")),
    "Agg_Tuyen": dict(
        description="Cuboid: tháng đón (khóa ngày đầu tháng) × zone đón × zone trả × hãng.",
        columns=keys("Pickup_Month_Key", "PU_Location_Key", "DO_Location_Key", "Route_Key", "Vendor_Key")
        + counts("trip_count", "trip_count_hl", "trip_count_no", "trip_duration_no")
        + amounts("total_amount", "total_amount_hl", "trip_distance_no")),
}

RELATIONSHIPS = [
    ("Agg_Ngay", "Pickup_Date_Key", "Dim_Date", "Date_Key"),
    ("Agg_Ngay", "PU_Location_Key", "Dim_Location", "Location_Key"),
    ("Agg_Ngay", "Vendor_Key", "Dim_Vendor", "Vendor_Key"),
    ("Agg_Ngay", "Payment_Type_Key", "Dim_PaymentType", "Payment_Type_Key"),
    ("Agg_Ngay", "RateCode_Key", "Dim_RateCode", "RateCode_Key"),
    ("Agg_Ngay", "Trip_Profile_Key", "Dim_TripProfile", "Trip_Profile_Key"),
    ("Agg_Don_Gio", "Pickup_Date_Key", "Dim_Date", "Date_Key"),
    ("Agg_Don_Gio", "Pickup_Time_Key", "Dim_Time", "Time_Key"),
    ("Agg_Don_Gio", "PU_Location_Key", "Dim_Location", "Location_Key"),
    ("Agg_Don_Gio", "Vendor_Key", "Dim_Vendor", "Vendor_Key"),
    ("Agg_Tra_Gio", "Dropoff_Date_Key", "Dim_Date", "Date_Key"),
    ("Agg_Tra_Gio", "Dropoff_Time_Key", "Dim_Time", "Time_Key"),
    ("Agg_Tra_Gio", "DO_Location_Key", "Dim_Location", "Location_Key"),
    ("Agg_Tuyen", "Pickup_Month_Key", "Dim_Date", "Date_Key"),
    ("Agg_Tuyen", "PU_Location_Key", "Dim_Location", "Location_Key"),
    ("Agg_Tuyen", "Route_Key", "Dim_Tuyen", "Route_Key"),
    ("Agg_Tuyen", "Vendor_Key", "Dim_Vendor", "Vendor_Key"),
]

MONTHS = [(f"{y}-{m:02d}", y * 100 + m) for y in (2024, 2025) for m in range(1, 13)]
COMPONENTS = [  # (thứ tự, nhãn, cột)
    (1, "Cước (fare)", "fare_amount"), (2, "Phụ phí giờ cao điểm/đêm", "extra"),
    (3, "Thuế MTA", "mta_tax"), (4, "Tiền tip", "tip_amount"), (5, "Phí cầu đường", "tolls_amount"),
    (6, "Phụ phí cải thiện", "improvement_surcharge"), (7, "Phụ phí tắc nghẽn NY", "congestion_surcharge"),
    (8, "Phí sân bay", "airport_fee"), (9, "Phí vùng CBD (từ 01/2025)", "cbd_congestion_fee"),
]
BRIDGE = [(1, "Doanh thu kỳ gốc"), (2, "Hiệu ứng số chuyến"), (3, "Hiệu ứng cơ cấu chuyến"),
          (4, "Hiệu ứng giá mỗi chuyến"), (5, "Chuyến bất thường (âm/outlier)")]


def m_literal_table(columns, rows):
    """#table với kiểu cột; columns = [(tên, kiểu M)]."""
    type_txt = ", ".join(f'#"{n}" = {t}' for n, t in columns)
    def lit(v):
        return f'"{v}"' if isinstance(v, str) else str(v)
    rows_txt = ", ".join("{" + ", ".join(lit(v) for v in r) + "}" for r in rows)
    return f"#table(type table [{type_txt}], {{{rows_txt}}})"


DISCONNECTED = {
    "Kỳ gốc": dict(
        description="Bảng rời: chọn tháng gốc để so sánh (mặc định 2024-05).",
        columns=[col("Kỳ gốc", STR, sort_by="YearMonth gốc"), col("YearMonth gốc", INT, hidden=True)],
        m=m_literal_table([("Kỳ gốc", "text"), ("YearMonth gốc", "Int64.Type")], MONTHS)),
    "Kỳ so sánh": dict(
        description="Bảng rời: chọn tháng so sánh (mặc định 2024-06).",
        columns=[col("Kỳ so sánh", STR, sort_by="YearMonth so sánh"), col("YearMonth so sánh", INT, hidden=True)],
        m=m_literal_table([("Kỳ so sánh", "text"), ("YearMonth so sánh", "Int64.Type")], MONTHS)),
    "Cầu doanh thu": dict(
        description="Các bước của cầu doanh thu (price–volume–mix).",
        columns=[col("Bước", STR, sort_by="Thứ tự bước"), col("Thứ tự bước", INT, hidden=True)],
        m=m_literal_table([("Bước", "text"), ("Thứ tự bước", "Int64.Type")],
                          [(b, i) for i, b in BRIDGE])),
    "Thành phần phí": dict(
        description="Các khoản cấu thành total_amount.",
        columns=[col("Thành phần", STR, sort_by="Thứ tự thành phần"),
                 col("Thứ tự thành phần", INT, hidden=True), col("Mã thành phần", STR, hidden=True)],
        m=m_literal_table([("Thành phần", "text"), ("Thứ tự thành phần", "Int64.Type"), ("Mã thành phần", "text")],
                          [("Doanh thu kỳ gốc", 0, "base")] + [(lbl, i, c) for i, lbl, c in COMPONENTS]
                          + [("Chênh lệch khác", 10, "other")])),
}

# ---------------------------------------------------------------------------
# Measure: (tên, DAX, format, thư mục, ẩn, mô tả)
# ---------------------------------------------------------------------------
YM0 = "VAR ym0 = [_YM gốc]"
YM1 = "VAR ym1 = [_YM so sánh]"


def at(expr, ym):
    return f"CALCULATE ( {expr}, REMOVEFILTERS ( 'Dim_Date' ), 'Dim_Date'[YearMonth] = {ym} )"


SEG = "CROSSJOIN ( VALUES ( 'Dim_TripProfile'[Distance_Band_Code] ), VALUES ( 'Dim_RateCode'[RateCode_Key] ) )"

MEASURES = [
    # --- Bộ định tuyến cuboid (aggregate navigator) ---
    ("_Lọc mức ngày", """
ISFILTERED ( 'Dim_Date'[Ngày] ) || ISFILTERED ( 'Dim_Date'[Day_Of_Month] )
    || ISFILTERED ( 'Dim_Date'[Thứ] ) || ISFILTERED ( 'Dim_Date'[Day_Of_Week_Num] )
    || ISFILTERED ( 'Dim_Date'[Day_Of_Week_Name] ) || ISFILTERED ( 'Dim_Date'[Loại ngày] )
    || ISFILTERED ( 'Dim_Date'[Is_Weekend] ) || ISFILTERED ( 'Dim_Date'[Loai_Ngay_Sort] )
    || ISFILTERED ( 'Dim_Date'[Date_Key] )""", None, "0. Định tuyến cuboid", True,
     "TRUE khi truy vấn cần mức chi tiết dưới tháng (Agg_Tuyen không trả lời được)."),
    ("_Nguồn", """
VAR tuyen = ISFILTERED ( 'Dim_Tuyen' )
VAR gio = ISFILTERED ( 'Dim_Time' )
VAR hoSo = ISFILTERED ( 'Dim_PaymentType' ) || ISFILTERED ( 'Dim_RateCode' ) || ISFILTERED ( 'Dim_TripProfile' )
VAR ngay = [_Lọc mức ngày]
RETURN
    SWITCH (
        TRUE (),
        tuyen, IF ( gio || hoSo || ngay, 0, 3 ),
        gio, IF ( hoSo, 0, 2 ),
        1
    )""", "0", "0. Định tuyến cuboid", True,
     "Cuboid nhỏ nhất chứa đủ các chiều đang lọc: 1 = Agg_Ngay, 2 = Agg_Don_Gio, 3 = Agg_Tuyen, 0 = không có (trả BLANK)."),
    # --- Khối lượng ---
    ("Số chuyến", """
SWITCH (
    [_Nguồn],
    1, SUM ( Agg_Ngay[trip_count] ),
    2, SUM ( Agg_Don_Gio[trip_count] ),
    3, SUM ( Agg_Tuyen[trip_count] )
)""", "#,0", "1. Khối lượng", False, "SUM(trip_count), lấy từ cuboid phù hợp. Additive."),
    ("Lượt đón", "[Số chuyến]", "#,0", "1. Khối lượng", False, "Số chuyến tính theo zone/giờ/ngày đón."),
    ("Lượt trả", """
IF (
    ISFILTERED ( 'Dim_Vendor' ) || ISFILTERED ( 'Dim_PaymentType' ) || ISFILTERED ( 'Dim_RateCode' )
        || ISFILTERED ( 'Dim_TripProfile' ) || ISFILTERED ( 'Dim_Tuyen' ),
    BLANK (),
    SUM ( Agg_Tra_Gio[trip_count] )
)""", "#,0", "1. Khối lượng", False, "Số chuyến tính theo zone/giờ/ngày trả (cuboid Agg_Tra_Gio)."),
    ("Số khách", """
SWITCH (
    [_Nguồn],
    1, SUM ( Agg_Ngay[passenger_count] ),
    2, SUM ( Agg_Don_Gio[passenger_count] )
)""", "#,0", "1. Khối lượng", False, "SUM(passenger_count). Chuyến Flex Fare không ghi số khách."),
    ("_Số ngày", "CALCULATE ( COUNTROWS ( 'Dim_Date' ), KEEPFILTERS ( 'Dim_Date'[Năm] <= 2025 ) )",
     "#,0", "1. Khối lượng", True, "Số ngày trong ngữ cảnh lọc (dùng để chuẩn hóa theo ngày)."),
    ("Chuyến bình quân/ngày", "DIVIDE ( [Số chuyến], [_Số ngày] )", "#,0", "1. Khối lượng", False,
     "Số chuyến chia số ngày: so sánh công bằng giữa ngày thường (5 ngày) và cuối tuần (2 ngày)."),
    ("Lượt trả bình quân/ngày", "DIVIDE ( [Lượt trả], [_Số ngày] )", "#,0", "1. Khối lượng", False, None),
    ("Khách mỗi chuyến", "DIVIDE ( [Số khách], [Số chuyến] )", "0.00", "1. Khối lượng", False, None),
    ("% chuyến trong ngày", "DIVIDE ( [Lượt đón], CALCULATE ( [Lượt đón], ALLSELECTED ( 'Dim_Time' ) ) )",
     "0.0%", "1. Khối lượng", False, "Tỷ trọng của từng giờ trong tổng lượt đón: so hình dạng xu hướng giữa các quận."),
    ("% số chuyến", "DIVIDE ( [Số chuyến], CALCULATE ( [Số chuyến], ALLSELECTED ( 'Dim_PaymentType' ) ) )",
     "0.0%", "1. Khối lượng", False, "Tỷ trọng hình thức thanh toán trong số chuyến."),
    ("% trong loại giá", """
DIVIDE ( [Số chuyến], CALCULATE ( [Số chuyến], ALLSELECTED ( 'Dim_TripProfile' ) ) )""",
     "0.0%", "1. Khối lượng", False, "Tỷ trọng của ô (nhóm khách × dải quãng đường) trong từng loại giá."),
    # --- Doanh thu ---
    ("Doanh thu", """
SWITCH (
    [_Nguồn],
    1, SUM ( Agg_Ngay[total_amount] ),
    2, SUM ( Agg_Don_Gio[total_amount] ),
    3, SUM ( Agg_Tuyen[total_amount] )
)""", "$#,0", "2. Doanh thu", False, "SUM(total_amount), tính theo nơi đón; gồm cả chuyến tiền âm (Report Q1, Q2, Q5)."),
    ("Doanh thu (triệu USD)", "DIVIDE ( [Doanh thu], 1000000 )", "#,0.0", "2. Doanh thu", False,
     "Doanh thu chia 1 triệu: dùng cho ma trận nhiều cột."),
    ("_Chuyến hợp lệ", """
SWITCH (
    [_Nguồn],
    1, CALCULATE ( SUM ( Agg_Ngay[trip_count] ), Agg_Ngay[is_outlier_trip] = FALSE (), Agg_Ngay[is_negative_amount] = FALSE () ),
    2, SUM ( Agg_Don_Gio[trip_count_hl] ),
    3, SUM ( Agg_Tuyen[trip_count_hl] )
)""", "#,0", "2. Doanh thu", True, "Chuyến không outlier và không âm tiền."),
    ("_Doanh thu hợp lệ", """
VAR v =
    SWITCH (
        [_Nguồn],
        1, CALCULATE ( SUM ( Agg_Ngay[total_amount] ), Agg_Ngay[is_outlier_trip] = FALSE (), Agg_Ngay[is_negative_amount] = FALSE () ),
        2, SUM ( Agg_Don_Gio[total_amount_hl] ),
        3, SUM ( Agg_Tuyen[total_amount_hl] )
    )
RETURN
    IF ( NOT ISBLANK ( v ), CONVERT ( v, DOUBLE ) )""", "$#,0", "2. Doanh thu", True,
     "Đổi sang số thực: phép chia trên kiểu Currency bị làm tròn 4 chữ số, làm lệch cầu doanh thu."),
    ("DT mỗi chuyến", "DIVIDE ( [_Doanh thu hợp lệ], [_Chuyến hợp lệ] )", "$#,0.00", "2. Doanh thu", False,
     "SUM(total_amount)/SUM(trip_count) trên chuyến hợp lệ. Non-additive: tính khi truy vấn (Report 4.3.2)."),
    ("% tip (thẻ)", """
IF (
    [_Nguồn] = 1,
    CALCULATE (
        DIVIDE ( SUM ( Agg_Ngay[tip_amount] ), SUM ( Agg_Ngay[fare_amount] ) ),
        KEEPFILTERS ( 'Dim_PaymentType'[payment_type] = 1 ),
        Agg_Ngay[is_outlier_trip] = FALSE ()
    )
)""", "0.0%", "2. Doanh thu", False,
     "SUM(tip)/SUM(fare), chỉ chuyến trả thẻ (tip tiền mặt không được ghi) và không outlier."),
    ("Số chuyến thẻ", """
IF (
    [_Nguồn] = 1,
    CALCULATE ( SUM ( Agg_Ngay[trip_count] ), KEEPFILTERS ( 'Dim_PaymentType'[payment_type] = 1 ),
        Agg_Ngay[is_outlier_trip] = FALSE () )
)""", "#,0", "2. Doanh thu", False, "Cỡ mẫu của % tip."),
    # --- Vận hành ---
    ("_Chuyến không outlier", """
SWITCH (
    [_Nguồn],
    1, CALCULATE ( SUM ( Agg_Ngay[trip_count] ), Agg_Ngay[is_outlier_trip] = FALSE () ),
    2, SUM ( Agg_Don_Gio[trip_count_no] ),
    3, SUM ( Agg_Tuyen[trip_count_no] )
)""", "#,0", "3. Vận hành", True, None),
    ("_Quãng đường không outlier", """
SWITCH (
    [_Nguồn],
    1, CALCULATE ( SUM ( Agg_Ngay[trip_distance] ), Agg_Ngay[is_outlier_trip] = FALSE () ),
    2, SUM ( Agg_Don_Gio[trip_distance_no] ),
    3, SUM ( Agg_Tuyen[trip_distance_no] )
)""", "#,0", "3. Vận hành", True, None),
    ("_Thời gian không outlier", """
SWITCH (
    [_Nguồn],
    1, CALCULATE ( SUM ( Agg_Ngay[trip_duration_sec] ), Agg_Ngay[is_outlier_trip] = FALSE () ),
    2, SUM ( Agg_Don_Gio[trip_duration_no] ),
    3, SUM ( Agg_Tuyen[trip_duration_no] )
)""", "#,0", "3. Vận hành", True, None),
    ("Tốc độ TB", "DIVIDE ( [_Quãng đường không outlier], DIVIDE ( [_Thời gian không outlier], 3600 ) )",
     '0.0 "mph"', "3. Vận hành", False,
     "SUM(trip_distance)/(SUM(trip_duration_sec)/3600), loại outlier (Report 4.3.2)."),
    ("Quãng đường TB", "DIVIDE ( [_Quãng đường không outlier], [_Chuyến không outlier] )", '0.00 "dặm"',
     "3. Vận hành", False, None),
    ("Thời gian TB", "DIVIDE ( [_Thời gian không outlier], [_Chuyến không outlier] ) / 60", '0.0 "phút"',
     "3. Vận hành", False, None),
    # --- Không gian ---
    ("Mật độ đón", "DIVIDE ( DIVIDE ( [Lượt đón], [_Số ngày] ), SUM ( 'Dim_Location'[Area_km2] ) )", "#,0.0",
     "4. Không gian", False, "Lượt đón mỗi ngày trên 1 km² (chuẩn hóa theo diện tích, tránh choropleth số tuyệt đối)."),
    ("Mật độ trả", "DIVIDE ( DIVIDE ( [Lượt trả], [_Số ngày] ), SUM ( 'Dim_Location'[Area_km2] ) )", "#,0.0",
     "4. Không gian", False, None),
    ("Lớp mật độ đón", """
VAR cur = [Mật độ đón]
VAR zones =
    FILTER (
        ADDCOLUMNS ( ALLSELECTED ( 'Dim_Location'[Mã bản đồ] ), "@d", [Mật độ đón] ),
        NOT ISBLANK ( [@d] )
    )
VAR n = COUNTROWS ( zones )
VAR below = COUNTROWS ( FILTER ( zones, [@d] < cur ) )
RETURN
    IF ( ISBLANK ( cur ) || n = 0, BLANK (), MIN ( 5, INT ( DIVIDE ( below, n ) * 5 ) + 1 ) )""",
     "0", "4. Không gian", False, "Lớp phân vị 1–5 (quintile) của mật độ đón giữa các zone đang hiển thị."),
    ("Lớp mật độ trả", """
VAR cur = [Mật độ trả]
VAR zones =
    FILTER (
        ADDCOLUMNS ( ALLSELECTED ( 'Dim_Location'[Mã bản đồ] ), "@d", [Mật độ trả] ),
        NOT ISBLANK ( [@d] )
    )
VAR n = COUNTROWS ( zones )
VAR below = COUNTROWS ( FILTER ( zones, [@d] < cur ) )
RETURN
    IF ( ISBLANK ( cur ) || n = 0, BLANK (), MIN ( 5, INT ( DIVIDE ( below, n ) * 5 ) + 1 ) )""",
     "0", "4. Không gian", False, None),
    ("Chỉ số DT so với TB tháng của quận", """
VAR tbThang =
    CALCULATE ( AVERAGEX ( VALUES ( 'Dim_Date'[Tháng] ), [Doanh thu] ), ALLSELECTED ( 'Dim_Date' ) )
RETURN
    DIVIDE ( [Doanh thu], tbThang )""",
     "0.00", "4. Không gian", False, "1,00 = bằng doanh thu tháng (T1–T12) trung bình của chính quận trong các năm đang chọn (tô nền ma trận)."),
]

# --- So sánh kỳ (MoM / YoY) ---
for base, fmt in (("Doanh thu", "$#,0"), ("Số chuyến", "#,0"), ("Số khách", "#,0"), ("DT mỗi chuyến", "$#,0.00")):
    MEASURES += [
        (f"{base} tháng trước", f"""
IF ( HASONEVALUE ( 'Dim_Date'[Năm-Tháng] ), CALCULATE ( [{base}], DATEADD ( 'Dim_Date'[Ngày], -1, MONTH ) ) )""",
         fmt, "5. So sánh kỳ", False, "DATEADD lùi 1 tháng (chỉ khi đang xem đúng 1 tháng)."),
        (f"{base} cùng kỳ năm trước", f"""
IF ( HASONEVALUE ( 'Dim_Date'[Năm] ), CALCULATE ( [{base}], SAMEPERIODLASTYEAR ( 'Dim_Date'[Ngày] ) ) )""",
         fmt, "5. So sánh kỳ", False, "SAMEPERIODLASTYEAR (chỉ khi đang xem trong 1 năm)."),
        (f"Δ% {base} MoM", f"""
VAR p = [{base} tháng trước]
RETURN IF ( NOT ISBLANK ( p ) && NOT ISBLANK ( [{base}] ), DIVIDE ( [{base}] - p, p ) )""",
         "+0.0%;-0.0%;0.0%", "5. So sánh kỳ", False, None),
        (f"Δ% {base} YoY", f"""
VAR p = [{base} cùng kỳ năm trước]
RETURN IF ( NOT ISBLANK ( p ) && NOT ISBLANK ( [{base}] ), DIVIDE ( [{base}] - p, p ) )""",
         "+0.0%;-0.0%;0.0%", "5. So sánh kỳ", False, None),
    ]
MEASURES += [
    ("Chênh lệch DT MoM", "VAR p = [Doanh thu tháng trước] RETURN IF ( NOT ISBLANK ( p ), [Doanh thu] - p )",
     "+$#,0;-$#,0;$0", "5. So sánh kỳ", False, None),
    ("Chênh lệch DT YoY", "VAR p = [Doanh thu cùng kỳ năm trước] RETURN IF ( NOT ISBLANK ( p ), [Doanh thu] - p )",
     "+$#,0;-$#,0;$0", "5. So sánh kỳ", False, None),
    ("% tip tháng trước", """
IF ( HASONEVALUE ( 'Dim_Date'[Năm-Tháng] ), CALCULATE ( [% tip (thẻ)], DATEADD ( 'Dim_Date'[Ngày], -1, MONTH ) ) )""",
     "0.0%", "5. So sánh kỳ", False, None),
    ("% tip cùng kỳ năm trước", """
IF ( HASONEVALUE ( 'Dim_Date'[Năm] ), CALCULATE ( [% tip (thẻ)], SAMEPERIODLASTYEAR ( 'Dim_Date'[Ngày] ) ) )""",
     "0.0%", "5. So sánh kỳ", False, None),
]


def kpi_text(name, cur, mom, yoy, kind="pct"):
    """Chuỗi ▲/▼ cho subtitle thẻ KPI; kind='pp' cho chỉ số dạng tỷ lệ (điểm %)."""
    if kind == "pct":
        d_mom, d_yoy = f"[{mom}]", f"[{yoy}]"
        fmt = '"0.0%"'
        unit = ""
    else:
        d_mom, d_yoy = f"[{cur}] - [{mom}]", f"[{cur}] - [{yoy}]"
        fmt = '"0.0"'
        unit = ' & " điểm %"'
    scale = "" if kind == "pct" else " * 100"
    return (name, f"""
VAR dm = IF ( NOT ISBLANK ( [{mom}] ) && NOT ISBLANK ( [{cur}] ), {d_mom} )
VAR dy = IF ( NOT ISBLANK ( [{yoy}] ) && NOT ISBLANK ( [{cur}] ), {d_yoy} )
VAR tm = IF ( ISBLANK ( dm ), BLANK (), IF ( dm >= 0, "▲ ", "▼ " ) & FORMAT ( ABS ( dm ){scale}, {fmt} ){unit} & " so với tháng trước" )
VAR ty = IF ( ISBLANK ( dy ), BLANK (), IF ( dy >= 0, "▲ ", "▼ " ) & FORMAT ( ABS ( dy ){scale}, {fmt} ){unit} & " so với cùng kỳ" )
RETURN
    SWITCH (
        TRUE (),
        NOT ISBLANK ( tm ) && NOT ISBLANK ( ty ), tm & "  ·  " & ty,
        NOT ISBLANK ( tm ), tm,
        NOT ISBLANK ( ty ), ty,
        "Chọn 1 năm hoặc 1 tháng để so sánh"
    )""", None, "6. Thẻ KPI", False, "Subtitle của thẻ KPI: ▲/▼ kèm số, không chỉ dựa vào màu."), (
        f"Màu {name}", f"""
VAR d = COALESCE ( IF ( NOT ISBLANK ( [{yoy}] ), {d_yoy} ), IF ( NOT ISBLANK ( [{mom}] ), {d_mom} ) )
RETURN IF ( ISBLANK ( d ), "#595959", IF ( d >= 0, "#2166AC", "#B2182B" ) )""",
        None, "7. Màu", True, None)


for kpi in (
    kpi_text("KPI Số chuyến", "Số chuyến", "Δ% Số chuyến MoM", "Δ% Số chuyến YoY"),
    kpi_text("KPI Số khách", "Số khách", "Δ% Số khách MoM", "Δ% Số khách YoY"),
    kpi_text("KPI Doanh thu", "Doanh thu", "Δ% Doanh thu MoM", "Δ% Doanh thu YoY"),
    kpi_text("KPI DT mỗi chuyến", "DT mỗi chuyến", "Δ% DT mỗi chuyến MoM", "Δ% DT mỗi chuyến YoY"),
    kpi_text("KPI % tip", "% tip (thẻ)", "% tip tháng trước", "% tip cùng kỳ năm trước", kind="pp"),
):
    MEASURES += list(kpi)

# --- Nâng cao 2 & 3: so sánh 2 kỳ, cầu doanh thu price–volume–mix ---
MEASURES += [
    ("_YM gốc", "SELECTEDVALUE ( 'Kỳ gốc'[YearMonth gốc], 202405 )", "0", "8. Hai kỳ", True, None),
    ("_YM so sánh", "SELECTEDVALUE ( 'Kỳ so sánh'[YearMonth so sánh], 202406 )", "0", "8. Hai kỳ", True, None),
    ("Tên kỳ gốc", "FORMAT ( [_YM gốc], \"0000-00\" )", None, "8. Hai kỳ", False, None),
    ("Tên kỳ so sánh", "FORMAT ( [_YM so sánh], \"0000-00\" )", None, "8. Hai kỳ", False, None),
    ("DT kỳ gốc", f"{YM0}\nRETURN {at('[Doanh thu]', 'ym0')}", "$#,0", "8. Hai kỳ", False, None),
    ("DT kỳ so sánh", f"{YM1}\nRETURN {at('[Doanh thu]', 'ym1')}", "$#,0", "8. Hai kỳ", False, None),
    ("Chuyến kỳ gốc", f"{YM0}\nRETURN {at('[Số chuyến]', 'ym0')}", "#,0", "8. Hai kỳ", False, None),
    ("Chuyến kỳ so sánh", f"{YM1}\nRETURN {at('[Số chuyến]', 'ym1')}", "#,0", "8. Hai kỳ", False, None),
    ("DT mỗi chuyến kỳ gốc", f"{YM0}\nRETURN {at('[DT mỗi chuyến]', 'ym0')}", "$#,0.00", "8. Hai kỳ", False, None),
    ("DT mỗi chuyến kỳ so sánh", f"{YM1}\nRETURN {at('[DT mỗi chuyến]', 'ym1')}", "$#,0.00", "8. Hai kỳ", False, None),
    ("Δ DT hai kỳ", "[DT kỳ so sánh] - [DT kỳ gốc]", "+$#,0;-$#,0;$0", "8. Hai kỳ", False,
     "Doanh thu kỳ so sánh trừ kỳ gốc."),
    ("Δ% DT hai kỳ", "DIVIDE ( [Δ DT hai kỳ], [DT kỳ gốc] )", "+0.0%;-0.0%;0.0%", "8. Hai kỳ", False, None),
    ("Δ% chuyến hai kỳ", "DIVIDE ( [Chuyến kỳ so sánh] - [Chuyến kỳ gốc], [Chuyến kỳ gốc] )",
     "+0.0%;-0.0%;0.0%", "8. Hai kỳ", False, None),
    ("Δ% DT mỗi chuyến hai kỳ", "DIVIDE ( [DT mỗi chuyến kỳ so sánh] - [DT mỗi chuyến kỳ gốc], [DT mỗi chuyến kỳ gốc] )",
     "+0.0%;-0.0%;0.0%", "8. Hai kỳ", False, None),
    ("Hiệu ứng số chuyến", f"""
{YM0}
{YM1}
VAR n0 = {at('[_Chuyến hợp lệ]', 'ym0')}
VAR n1 = {at('[_Chuyến hợp lệ]', 'ym1')}
VAR r0 = DIVIDE ( {at('[_Doanh thu hợp lệ]', 'ym0')}, n0 )
RETURN ( n1 - n0 ) * r0""", "+$#,0;-$#,0;$0", "9. Cầu doanh thu", False,
     "(N1 − N0) × DT mỗi chuyến kỳ gốc, trên chuyến hợp lệ."),
    ("Hiệu ứng cơ cấu chuyến", f"""
{YM0}
{YM1}
VAR tong0 = {at('[_Chuyến hợp lệ]', 'ym0')}
VAR tong1 = {at('[_Chuyến hợp lệ]', 'ym1')}
RETURN
    tong1
        * SUMX (
            {SEG},
            VAR n0 = {at('[_Chuyến hợp lệ]', 'ym0')}
            VAR n1 = {at('[_Chuyến hợp lệ]', 'ym1')}
            VAR r0 = DIVIDE ( {at('[_Doanh thu hợp lệ]', 'ym0')}, n0 )
            RETURN ( DIVIDE ( n1, tong1 ) - DIVIDE ( n0, tong0 ) ) * r0
        )""", "+$#,0;-$#,0;$0", "9. Cầu doanh thu", False,
     "N1 × Σ (tỷ trọng kỳ so sánh − tỷ trọng kỳ gốc) × DT mỗi chuyến kỳ gốc; nhóm = dải quãng đường × loại giá. Lưu ý: tên biến DAX không phân biệt hoa thường."),
    ("Hiệu ứng giá mỗi chuyến", f"""
{YM0}
{YM1}
VAR tong1 = {at('[_Chuyến hợp lệ]', 'ym1')}
RETURN
    tong1
        * SUMX (
            {SEG},
            VAR n0 = {at('[_Chuyến hợp lệ]', 'ym0')}
            VAR n1 = {at('[_Chuyến hợp lệ]', 'ym1')}
            VAR r0 = DIVIDE ( {at('[_Doanh thu hợp lệ]', 'ym0')}, n0 )
            VAR r1 = DIVIDE ( {at('[_Doanh thu hợp lệ]', 'ym1')}, n1 )
            RETURN DIVIDE ( n1, tong1 ) * ( r1 - r0 )
        )""", "+$#,0;-$#,0;$0", "9. Cầu doanh thu", False,
     "N1 × Σ tỷ trọng kỳ so sánh × (DT mỗi chuyến kỳ so sánh − kỳ gốc) trong từng nhóm."),
    ("Hiệu ứng chuyến bất thường", f"""
{YM0}
{YM1}
RETURN
    ( {at('[Doanh thu]', 'ym1')} - {at('[_Doanh thu hợp lệ]', 'ym1')} )
        - ( {at('[Doanh thu]', 'ym0')} - {at('[_Doanh thu hợp lệ]', 'ym0')} )""",
     "+$#,0;-$#,0;$0", "9. Cầu doanh thu", False, "Phần chênh lệch do chuyến tiền âm hoặc outlier."),
    ("Cầu doanh thu", """
SWITCH (
    SELECTEDVALUE ( 'Cầu doanh thu'[Thứ tự bước] ),
    1, [DT kỳ gốc],
    2, [Hiệu ứng số chuyến],
    3, [Hiệu ứng cơ cấu chuyến],
    4, [Hiệu ứng giá mỗi chuyến],
    5, [Hiệu ứng chuyến bất thường]
)""", "$#,0", "9. Cầu doanh thu", False, "Giá trị từng bước của waterfall; tổng = doanh thu kỳ so sánh."),
    ("_Thành phần", """
SWITCH (
    SELECTEDVALUE ( 'Thành phần phí'[Mã thành phần] ),
""" + ",\n".join(f'    "{c}", SUM ( Agg_Ngay[{c}] )' for _, _, c in COMPONENTS) + """
)""", "$#,0", "9. Cầu doanh thu", True, None),
    ("Cầu theo thành phần phí", f"""
{YM0}
{YM1}
VAR code = SELECTEDVALUE ( 'Thành phần phí'[Mã thành phần] )
VAR comp1 = {at('[_Thành phần]', 'ym1')}
VAR comp0 = {at('[_Thành phần]', 'ym0')}
VAR sumDelta =
    SUMX (
        FILTER ( ALL ( 'Thành phần phí' ), NOT 'Thành phần phí'[Mã thành phần] IN {{ "base", "other" }} ),
        {at('[_Thành phần]', 'ym1')} - {at('[_Thành phần]', 'ym0')}
    )
RETURN
    SWITCH (
        code,
        "base", [DT kỳ gốc],
        "other", [Δ DT hai kỳ] - sumDelta,
        comp1 - comp0
    )""", "$#,0", "9. Cầu doanh thu", False,
     "Waterfall theo khoản phí: kỳ gốc + Δ từng khoản + chênh lệch khác = kỳ so sánh."),
    ("_Thành phần hợp lệ", """
CALCULATE (
    [_Thành phần],
    Agg_Ngay[is_outlier_trip] = FALSE (),
    Agg_Ngay[is_negative_amount] = FALSE ()
)""", "$#,0", "9. Cầu doanh thu", True, "Tiền của một khoản phí, chỉ tính chuyến hợp lệ (như DT mỗi chuyến)."),
    ("Δ mỗi chuyến theo thành phần", f"""
{YM0}
{YM1}
VAR code = SELECTEDVALUE ( 'Thành phần phí'[Mã thành phần] )
VAR n0 = {at('[_Chuyến hợp lệ]', 'ym0')}
VAR n1 = {at('[_Chuyến hợp lệ]', 'ym1')}
VAR deltaTrip =
    DIVIDE ( {at('[_Doanh thu hợp lệ]', 'ym1')}, n1 ) - DIVIDE ( {at('[_Doanh thu hợp lệ]', 'ym0')}, n0 )
VAR sumComp =
    SUMX (
        FILTER ( ALL ( 'Thành phần phí' ), NOT 'Thành phần phí'[Mã thành phần] IN {{ "base", "other" }} ),
        DIVIDE ( {at('[_Thành phần hợp lệ]', 'ym1')}, n1 ) - DIVIDE ( {at('[_Thành phần hợp lệ]', 'ym0')}, n0 )
    )
RETURN
    SWITCH (
        TRUE (),
        code = "base", BLANK (),
        code = "other", deltaTrip - sumComp,
        DIVIDE ( {at('[_Thành phần hợp lệ]', 'ym1')}, n1 ) - DIVIDE ( {at('[_Thành phần hợp lệ]', 'ym0')}, n0 )
    )""", "+$#,0.00;-$#,0.00;$0.00", "9. Cầu doanh thu", False,
     "Thay đổi USD mỗi chuyến (chuyến hợp lệ) của từng khoản phí; \"Chênh lệch khác\" là phần total_amount "
     "không khớp tổng các khoản (Flex Fare, Vendor 1). Tổng các dòng = Δ DT mỗi chuyến (Nâng cao 3)."),
    ("Kết luận hai kỳ", """
VAR d = [Δ DT hai kỳ]
VAR v = [Hiệu ứng số chuyến]
VAR p = [Hiệu ứng giá mỗi chuyến] + [Hiệu ứng cơ cấu chuyến]
RETURN
    "Doanh thu " & [Tên kỳ so sánh] & IF ( d >= 0, " tăng ", " giảm " )
        & FORMAT ( ABS ( [Δ% DT hai kỳ] ), "0.0%" ) & " so với " & [Tên kỳ gốc]
        & " (" & FORMAT ( d, "+$#,0;-$#,0" ) & "). Phần lớn do "
        & IF ( ABS ( v ) >= ABS ( p ), "số chuyến thay đổi", "giá trị mỗi chuyến thay đổi" ) & "."
""", None, "8. Hai kỳ", False, "Tiêu đề động nêu insight (title nêu kết luận)."),
    # --- Màu ---
    ("Màu quận", """
SWITCH (
    SELECTEDVALUE ( 'Dim_Location'[Quận] ),
    "Manhattan", "#0072B2",
    "Brooklyn", "#E69F00",
    "Queens", "#009E73",
    "Bronx", "#CC79A7",
    "Staten Island", "#56B4E9",
    "EWR", "#D55E00",
    "#999999"
)""", None, "7. Màu", True, "Okabe–Ito, cố định cho mọi trang."),
    ("Màu Δ hai kỳ", 'IF ( [Δ DT hai kỳ] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ mỗi chuyến", 'IF ( [Δ mỗi chuyến theo thành phần] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ% DT MoM", 'IF ( [Δ% Doanh thu MoM] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ% DT YoY", 'IF ( [Δ% Doanh thu YoY] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ% chuyến MoM", 'IF ( [Δ% Số chuyến MoM] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ% chuyến YoY", 'IF ( [Δ% Số chuyến YoY] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ% chuyến hai kỳ", 'IF ( [Δ% chuyến hai kỳ] >= 0, "#2166AC", "#B2182B" )', None, "7. Màu", True, None),
    ("Màu Δ% DT mỗi chuyến hai kỳ", 'IF ( [Δ% DT mỗi chuyến hai kỳ] >= 0, "#2166AC", "#B2182B" )',
     None, "7. Màu", True, None),
    ("Cảnh báo tăng trưởng", """
VAR m = [Δ% Doanh thu MoM]
VAR y = [Δ% Doanh thu YoY]
RETURN
    IF ( ( NOT ISBLANK ( m ) && m < -0.1 ) || ( NOT ISBLANK ( y ) && y < -0.1 ), "⚠ giảm hơn 10%" )""",
     None, "5. So sánh kỳ", False, "Cảnh báo ngoại lệ: doanh thu giảm quá 10% so với tháng trước hoặc cùng kỳ."),
    ("Màu theo cỡ mẫu", 'IF ( [Số chuyến thẻ] < 1000, "#BBBBBB", "#1F3B57" )', None, "7. Màu", True,
     "Nhóm có dưới 1.000 chuyến thẻ tô xám: tỷ lệ không ổn định."),
    ("Màu tốc độ theo cỡ mẫu", 'IF ( [_Chuyến không outlier] < 1000, "#BBBBBB", "#1F3B57" )', None, "7. Màu", True, None),
    # --- Tiêu đề động ---
    ("Bối cảnh lọc", """
VAR y = IF ( HASONEVALUE ( 'Dim_Date'[Năm] ), FORMAT ( VALUES ( 'Dim_Date'[Năm] ), "0" ), "2024–2025" )
VAR m = IF ( HASONEVALUE ( 'Dim_Date'[Tháng] ), " · " & VALUES ( 'Dim_Date'[Tháng] ), "" )
VAR b = IF ( ISFILTERED ( 'Dim_Location'[Quận] ),
    " · " & CONCATENATEX ( VALUES ( 'Dim_Location'[Quận] ), 'Dim_Location'[Quận], ", " ), " · Toàn thành phố" )
VAR v = IF ( ISFILTERED ( 'Dim_Vendor'[Hãng] ),
    " · " & CONCATENATEX ( VALUES ( 'Dim_Vendor'[Hãng] ), 'Dim_Vendor'[Hãng], ", " ), "" )
RETURN y & m & b & v""", None, "6. Thẻ KPI", False, "Ghi bộ lọc đang áp dụng (subtitle)."),
    ("Tiêu đề zone", """
"Zone " & SELECTEDVALUE ( 'Dim_Location'[Tên zone], "(nhiều zone)" ) & " · "
    & SELECTEDVALUE ( 'Dim_Location'[Quận], "" ) & " · " & SELECTEDVALUE ( 'Dim_Location'[Vùng dịch vụ], "" )""",
     None, "6. Thẻ KPI", False, None),
    ("Tiêu đề ngày", """
VAR d = SELECTEDVALUE ( 'Dim_Date'[Ngày] )
RETURN IF ( ISBLANK ( d ), "Chọn một ngày", "Ngày " & FORMAT ( d, "dd/MM/yyyy" ) & " · " & SELECTEDVALUE ( 'Dim_Date'[Thứ] ) )""",
     None, "6. Thẻ KPI", False, None),
    ("Lượt đón TB cùng thứ", """
VAR d = SELECTEDVALUE ( 'Dim_Date'[Ngày] )
VAR dow = WEEKDAY ( d, 2 )
VAR y = YEAR ( d )
RETURN
    IF (
        NOT ISBLANK ( d ),
        CALCULATE (
            AVERAGEX ( VALUES ( 'Dim_Date'[Ngày] ), [Lượt đón] ),
            REMOVEFILTERS ( 'Dim_Date' ),
            'Dim_Date'[Day_Of_Week_Num] = dow,
            'Dim_Date'[Năm] = y
        )
    )""", "#,0", "1. Khối lượng", False, "Trung bình lượt đón các ngày cùng thứ trong năm (đối chiếu trang Chi tiết ngày)."),
]

FIELD_PARAMS = {
    "Chọn chỉ số": dict(
        description="Field parameter: đổi chỉ số trên biểu đồ xu hướng theo giờ.",
        items=[("Tỷ trọng trong ngày", "'_Chỉ số'[% chuyến trong ngày]"), ("Lượt đón", "'_Chỉ số'[Lượt đón]"),
               ("Doanh thu", "'_Chỉ số'[Doanh thu]"), ("DT mỗi chuyến", "'_Chỉ số'[DT mỗi chuyến]"),
               ("Tốc độ TB", "'_Chỉ số'[Tốc độ TB]")]),
    "Phân tích theo": dict(
        description="Field parameter: đổi chiều phân tích (pivot).",
        items=[("Quận", "'Dim_Location'[Quận]"), ("Hãng", "'Dim_Vendor'[Hãng]"),
               ("Nhóm thanh toán", "'Dim_PaymentType'[Nhóm thanh toán]"), ("Loại giá", "'Dim_RateCode'[Loại giá]"),
               ("Dải quãng đường", "'Dim_TripProfile'[Dải quãng đường]"),
               ("Nhóm khách", "'Dim_TripProfile'[Nhóm khách]")]),
    "Đón / Trả": dict(
        description="Field parameter: heatmap trang Thời gian hiển thị lượt đón hoặc lượt trả bình quân/ngày.",
        items=[("Lượt đón", "'_Chỉ số'[Chuyến bình quân/ngày]"),
               ("Lượt trả", "'_Chỉ số'[Lượt trả bình quân/ngày]")]),
}


# ---------------------------------------------------------------------------
# Ghi TMDL
# ---------------------------------------------------------------------------
def indent_expr(expr, level):
    lines = expr.strip("\n").split("\n")
    return "\n".join((T * level + ln) if ln.strip() else "" for ln in lines)


def write_column(out, c, calculated=False):
    if c["description"]:
        out.append(f"{T}/// {c['description']}")
    if c.get("expr"):
        out.append(f"{T}column {q(c['name'])} = {c['expr']}")
    else:
        out.append(f"{T}column {q(c['name'])}")
    out.append(f"{T*2}dataType: {c['dtype']}")
    if c["hidden"]:
        out.append(f"{T*2}isHidden")
    if c["key"]:
        out.append(f"{T*2}isKey")
    if c["fmt"]:
        out.append(f"{T*2}formatString: {c['fmt']}")
    out.append(f"{T*2}summarizeBy: {c['summarize']}")
    if c.get("expr"):
        pass
    elif calculated:
        out.append(f"{T*2}isNameInferred")
        out.append(f"{T*2}sourceColumn: [{c['source']}]")
    else:
        out.append(f"{T*2}sourceColumn: {c['source']}")
    if c["sort_by"]:
        out.append(f"{T*2}sortByColumn: {q(c['sort_by'])}")
    out.append("")


def write_hierarchies(out, hierarchies):
    for h, levels in (hierarchies or {}).items():
        out.append(f"{T}hierarchy {q(h)}")
        out.append("")
        for lv in levels:
            out.append(f"{T*2}level {q(lv)}")
            out.append(f"{T*3}column: {q(lv)}")
            out.append("")


def m_partition(table, m_expr):
    return [f"{T}partition {q(table)} = m", f"{T*2}mode: import", f"{T*2}source =",
            indent_expr(m_expr, 4), ""]


def parquet_m(table, columns, replace=None):
    types = ", ".join(f'{{"{c["source"]}", {M_TYPES[c["dtype"]]}}}' for c in columns if not c.get("expr"))
    steps = [f'Source = Parquet.Document(File.Contents(DataFolder & "{table}.parquet"))',
             f"Typed = Table.TransformColumnTypes(Source, {{{types}}})"]
    last = "Typed"
    for i, (src, old, new) in enumerate(replace or []):
        step = f"Relabel{i + 1}"
        steps.append(f'{step} = Table.ReplaceValue({last}, "{old}", "{new}", Replacer.ReplaceValue, {{"{src}"}})')
        last = step
    body = ",\n    ".join(steps)
    return f"let\n    {body}\nin\n    {last}"


def write_table(path, name, spec, measures=None, m_expr=None, calc_expr=None):
    out = []
    if spec.get("description"):
        out.append(f"/// {spec['description']}")
    out.append(f"table {q(name)}")
    if spec.get("data_category"):
        out.append(f"{T}dataCategory: {spec['data_category']}")
    out.append("")
    for (mname, dax, fmt, folder, hidden, desc) in (measures or []):
        if desc:
            out.append(f"{T}/// {desc}")
        out.append(f"{T}measure {q(mname)} =")
        out.append(indent_expr(dax, 3))
        if fmt:
            out.append(f"{T*2}formatString: {fmt}")
        if folder:
            out.append(f"{T*2}displayFolder: {folder}")
        if hidden:
            out.append(f"{T*2}isHidden")
        out.append("")
    for c in spec.get("columns", []):
        write_column(out, c, calculated=calc_expr is not None)
    write_hierarchies(out, spec.get("hierarchies"))
    if calc_expr is not None:
        out += [f"{T}partition {q(name)} = calculated", f"{T*2}mode: import", f"{T*2}source =",
                indent_expr(calc_expr, 4), ""]
    else:
        out += m_partition(name, m_expr or parquet_m(name, spec["columns"], spec.get("replace")))
    out.append(f"{T}annotation PBI_ResultType = Table")
    out.append("")
    path.write_text("\n".join(out), encoding="utf-8")


def write_field_param(path, name, spec):
    rows = ",\n".join(f'    ( "{lbl}", NAMEOF ( {ref} ), {i} )' for i, (lbl, ref) in enumerate(spec["items"]))
    out = [f"/// {spec['description']}", f"table {q(name)}", "",
           f"{T}column {q(name)}", f"{T*2}dataType: string", f"{T*2}summarizeBy: none",
           f"{T*2}sourceColumn: [Value1]", f"{T*2}sortByColumn: {q(name + ' thứ tự')}", "",
           f"{T*2}relatedColumnDetails", f"{T*3}groupByColumn: {q(name + ' trường')}", "",
           f"{T}column {q(name + ' trường')}", f"{T*2}dataType: string", f"{T*2}isHidden",
           f"{T*2}summarizeBy: none", f"{T*2}sourceColumn: [Value2]",
           f"{T*2}sortByColumn: {q(name + ' thứ tự')}", "",
           f"{T*2}extendedProperty ParameterMetadata =", f"{T*4}{{", f'{T*4}  "version": 3,',
           f'{T*4}  "kind": 2', f"{T*4}}}", "",
           f"{T}column {q(name + ' thứ tự')}", f"{T*2}dataType: int64", f"{T*2}isHidden",
           f"{T*2}summarizeBy: sum", f"{T*2}sourceColumn: [Value3]", "",
           f"{T}partition {q(name)} = calculated", f"{T*2}mode: import", f"{T*2}source =",
           f"{T*4}{{", indent_expr(rows, 4), f"{T*4}}}", "",
           f"{T}annotation PBI_Id = {uuid.uuid5(uuid.NAMESPACE_URL, name).hex}", ""]
    path.write_text("\n".join(out), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-folder", default=str(REPO / "warehouse" / "olap"))
    args = ap.parse_args()
    folder = str(Path(args.data_folder).resolve()).rstrip("\\/") + "\\"

    definition = SM / "definition"
    shutil.rmtree(definition, ignore_errors=True)
    (definition / "tables").mkdir(parents=True)

    (SM / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": guid("semantic-model")}}, indent=2), encoding="utf-8")
    (SM / "definition.pbism").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "settings": {}}, indent=2), encoding="utf-8")

    (definition / "database.tmdl").write_text(
        f"database {NAME}\n{T}compatibilityLevel: 1601\n\n", encoding="utf-8")
    all_tables = ["_Chỉ số", *TABLES, *DISCONNECTED, *FIELD_PARAMS]
    order = json.dumps(["DataFolder", *TABLES, *DISCONNECTED, "_Chỉ số"], ensure_ascii=False)
    model = [
        "model Model", f"{T}culture: en-US", f"{T}defaultPowerBIDataSourceVersion: powerBI_V3",
        f"{T}discourageImplicitMeasures", f"{T}sourceQueryCulture: en-US", f"{T}dataAccessOptions",
        f"{T*2}legacyRedirects", f"{T*2}returnErrorValuesAsNull", "",
        "annotation __PBI_TimeIntelligenceEnabled = 0", "",
        f"annotation PBI_QueryOrder = {order}", "",
        *[f"ref table {q(t)}" for t in all_tables], "",
    ]
    (definition / "model.tmdl").write_text("\n".join(model), encoding="utf-8")
    (definition / "expressions.tmdl").write_text(
        f'expression DataFolder = "{folder}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"{T}annotation PBI_ResultType = Text\n\n", encoding="utf-8")

    rel = []
    for f_tab, f_col, t_tab, t_col in RELATIONSHIPS:
        rel += [f"relationship {guid(f'{f_tab}.{f_col}')}", f"{T}fromColumn: {f_tab}.{f_col}",
                f"{T}toColumn: {t_tab}.{t_col}", ""]
    (definition / "relationships.tmdl").write_text("\n".join(rel), encoding="utf-8")

    tables_dir = definition / "tables"
    write_table(tables_dir / "_Chỉ số.tmdl", "_Chỉ số",
                dict(description="Bảng chứa measure (calculated measure, tương ứng MDX WITH MEMBER).",
                     columns=[col("Ẩn", STR, hidden=True)]),
                measures=MEASURES, m_expr='#table(type table [#"Ẩn" = text], {})')
    for name, spec in TABLES.items():
        write_table(tables_dir / f"{name}.tmdl", name, spec)
    for name, spec in DISCONNECTED.items():
        write_table(tables_dir / f"{name}.tmdl", name, spec, m_expr=spec["m"])
    for name, spec in FIELD_PARAMS.items():
        write_field_param(tables_dir / f"{name.replace(' / ', ' - ')}.tmdl", name, spec)

    print(f"Semantic model: {SM}")
    print(f"  {len(all_tables)} bảng, {len(RELATIONSHIPS)} quan hệ, {len(MEASURES)} measure")
    print(f"  DataFolder = {folder}")


if __name__ == "__main__":
    main()
