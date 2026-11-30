-- =====================================================================
-- Tầng STAGING — chạy trên file warehouse/taxi_stage.duckdb
-- Thứ tự chạy trên cùng file: init_metadata.sql -> extend_metadata.sql -> create_stage.sql
-- (schema etl và schema stage nằm chung một file, xem sql/README.md)
-- Chạy lại nhiều lần an toàn (IF NOT EXISTS).
-- =====================================================================
BEGIN TRANSACTION;

CREATE SCHEMA IF NOT EXISTS stage;

-- ---------------------------------------------------------------------
-- Luồng trip_to_stage (file_incremental): mỗi file Parquet tháng được nạp
-- trong 1 giao dịch cùng với bản ghi etl.loaded_files.
-- Áp dụng tại bước này: TRIP_PERIOD (loại), PASSENGER_UNKNOWN,
-- TRIP_OUTLIER, NEGATIVE_AMOUNT (gắn cờ).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stage.stg_yellow_taxi_trips (
    -- 20 cột gốc (giữ tên nguồn, riêng Airport_fee đổi thành chữ thường)
    VendorID                INTEGER,
    tpep_pickup_datetime    TIMESTAMP NOT NULL,
    tpep_dropoff_datetime   TIMESTAMP NOT NULL,
    passenger_count         INTEGER,          -- NULL ở chuyến Flex Fare
    trip_distance           DOUBLE,
    RatecodeID              INTEGER,          -- NULL ở chuyến Flex Fare
    store_and_fwd_flag      VARCHAR,
    PULocationID            INTEGER,
    DOLocationID            INTEGER,
    payment_type            INTEGER,
    fare_amount             DOUBLE,
    extra                   DOUBLE,
    mta_tax                 DOUBLE,
    tip_amount              DOUBLE,
    tolls_amount            DOUBLE,
    improvement_surcharge   DOUBLE,
    total_amount            DOUBLE,
    congestion_surcharge    DOUBLE,
    airport_fee             DOUBLE,           -- nguồn: Airport_fee
    cbd_congestion_fee      DOUBLE,           -- gán 0 cho file năm 2024 (phí chưa tồn tại)

    -- Cột tính trong trip_to_stage
    trip_duration_sec       INTEGER,          -- epoch(dropoff) - epoch(pickup)
    speed_mph               DOUBLE,           -- trip_distance / (trip_duration_sec / 3600); NULL nếu duration <= 0
    passenger_group_code    TINYINT NOT NULL, -- 0 = Unknown (NULL hoặc 0 khách), 1 = 1 khách, 2 = 2–4 khách, 3 = từ 5 khách
    distance_band_code      TINYINT NOT NULL, -- 0 = <= 0 dặm, 1 = (0; 2), 2 = [2; 5), 3 = [5; 10), 4 = >= 10 dặm
    is_flex_fare            BOOLEAN NOT NULL, -- payment_type = 0
    is_outlier_trip         BOOLEAN NOT NULL, -- rule TRIP_OUTLIER
    is_negative_amount      BOOLEAN NOT NULL, -- rule NEGATIVE_AMOUNT

    -- Lineage: đường dẫn tương đối của file, khớp etl.loaded_files.source_file
    source_file             VARCHAR NOT NULL
);

-- ---------------------------------------------------------------------
-- Luồng lookup_to_stage (full_refresh): giữ giá trị gốc, kể cả chuỗi 'N/A'.
-- Chuẩn hóa Borough ('N/A' -> 'Unknown') thực hiện khi nạp Dim_Location.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stage.stg_taxi_zone_lookup (
    LocationID      INTEGER NOT NULL,
    Borough         VARCHAR,
    Zone            VARCHAR,
    service_zone    VARCHAR,
    source_file     VARCHAR NOT NULL
);

-- ---------------------------------------------------------------------
-- Luồng boundary_to_stage (full_refresh): 263 polygon từ taxi_zones.shp.
-- Hình học được chuyển từ EPSG:2263 (feet) sang WGS84 (EPSG:4326) bằng
-- geopandas rồi lưu dạng WKT, để không phụ thuộc extension spatial.
-- Bỏ OBJECTID, Shape_Leng, Shape_Area (đơn vị không nhất quán; nối qua LocationID).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stage.stg_taxi_zone_boundary (
    LocationID      INTEGER NOT NULL,
    zone            VARCHAR,
    borough         VARCHAR,
    geometry_wkt    VARCHAR NOT NULL,
    source_file     VARCHAR NOT NULL
);

COMMIT;
