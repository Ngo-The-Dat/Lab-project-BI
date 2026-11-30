-- =====================================================================
-- Tầng DDS (Star Schema) — chạy trên file warehouse/taxi_dds.duckdb
-- Thứ tự: create_dds.sql -> seed_dds_dimensions.sql
-- Bảng nằm ở schema mặc định (main). Khi ETL ATTACH file này với alias
-- "dds" thì truy cập bằng dds.Fact_TaxiTrip, dds.Dim_Date, ...
-- Chạy lại nhiều lần an toàn (IF NOT EXISTS).
--
-- Ràng buộc:
--   * Bảng Dim có PRIMARY KEY (surrogate key), cần cả cho ON CONFLICT khi nạp SCD1.
--   * Fact_TaxiTrip có PRIMARY KEY Trip_Fact_Key và 10 FOREIGN KEY tới các Dim.
--     DuckDB từ chối khóa Dim không tồn tại và không cho xóa dòng Dim đang được
--     Fact tham chiếu; UPDATE thuộc tính Dim (SCD1) vẫn chạy bình thường.
--     Đổi lại, nạp hàng loạt chậm hơn (đo trên 2,96 triệu dòng: 7,1s so với 0,6s).
--   * Tạo Dim trước Fact; muốn DROP một Dim phải DROP Fact trước.
--   * Độ đo tiền/quãng đường dùng DOUBLE (FLOAT của DuckDB là số thực 32-bit,
--     cộng dồn 90 triệu dòng sẽ sai số).
-- =====================================================================
BEGIN TRANSACTION;

-- ---------------------------------------------------------------------
-- Dim_Date (SCD0) — đóng 2 vai: ngày đón / ngày trả
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_Date (
    Date_Key            INTEGER PRIMARY KEY,  -- YYYYMMDD; -1 = không xác định
    Full_Date           DATE UNIQUE,          -- NULL ở dòng -1
    Day_Of_Month        INTEGER,
    Day_Of_Week_Num     INTEGER,              -- ISO: 1 = Monday ... 7 = Sunday
    Day_Of_Week_Name    VARCHAR NOT NULL,
    Is_Weekend          VARCHAR NOT NULL,     -- 'Weekend' / 'Weekday'
    Month_Num           INTEGER,
    Month_Name          VARCHAR NOT NULL,
    Quarter_Num         INTEGER,
    Quarter_Name        VARCHAR NOT NULL,     -- 'Q1'..'Q4'
    Year                INTEGER
);

-- ---------------------------------------------------------------------
-- Dim_Time (SCD0) — 24 khung giờ, đóng 2 vai: giờ đón / giờ trả
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_Time (
    Time_Key            INTEGER PRIMARY KEY,  -- 0..23; -1 = không xác định
    Hour_24             INTEGER UNIQUE,       -- NULL ở dòng -1
    Time_Of_Day_Bucket  VARCHAR NOT NULL,     -- Morning 6–11, Afternoon 12–17, Evening 18–21, Night 22–5
    Time_Of_Day_Sort    INTEGER NOT NULL      -- 1..4 theo thứ tự trên; dùng "Sort by column" trong Power BI
);

-- ---------------------------------------------------------------------
-- Dim_Location (SCD1) — nạp từ stage.stg_taxi_zone_lookup + stg_taxi_zone_boundary
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_Location (
    Location_Key        INTEGER PRIMARY KEY,  -- = LocationID (1..265); -1 = mã không tra được
    LocationID          INTEGER UNIQUE,       -- NULL ở dòng -1
    Zone_Name           VARCHAR NOT NULL,
    Borough_Name        VARCHAR NOT NULL,     -- Manhattan, Brooklyn, Queens, Bronx, Staten Island, EWR, Unknown
    Service_Zone        VARCHAR NOT NULL,     -- Yellow Zone, Boro Zone, Airports, EWR, Unknown
    Geometry_Polygon    VARCHAR               -- WKT, WGS84 (EPSG:4326); NULL cho 264, 265, -1
);

-- ---------------------------------------------------------------------
-- Dim_Vendor (SCD0)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_Vendor (
    Vendor_Key          INTEGER PRIMARY KEY,  -- -1 = không xác định
    VendorID            INTEGER UNIQUE,
    Vendor_Name         VARCHAR NOT NULL
);

-- ---------------------------------------------------------------------
-- Dim_RateCode (SCD0)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_RateCode (
    RateCode_Key        INTEGER PRIMARY KEY,  -- -1 = mã bất thường
    RatecodeID          INTEGER UNIQUE,
    RateCode_Name       VARCHAR NOT NULL
);

-- ---------------------------------------------------------------------
-- Dim_PaymentType (SCD0)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_PaymentType (
    Payment_Type_Key    INTEGER PRIMARY KEY,  -- -1 = không xác định
    payment_type        INTEGER UNIQUE,
    Payment_Type_Name   VARCHAR NOT NULL
);

-- ---------------------------------------------------------------------
-- Dim_TripProfile (SCD0) — 4 nhóm khách x 5 dải quãng đường = 20 dòng
-- Trip_Profile_Key = Passenger_Group_Code * 5 + Distance_Band_Code + 1
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Dim_TripProfile (
    Trip_Profile_Key        INTEGER PRIMARY KEY,
    Passenger_Group_Code    INTEGER NOT NULL,  -- = stage.passenger_group_code
    Distance_Band_Code      INTEGER NOT NULL,  -- = stage.distance_band_code
    Passenger_Group         VARCHAR NOT NULL,
    Distance_Band           VARCHAR NOT NULL,
    UNIQUE (Passenger_Group_Code, Distance_Band_Code)
);

-- ---------------------------------------------------------------------
-- Fact_TaxiTrip — grain: 1 dòng = 1 chuyến taxi (Transaction Fact)
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS seq_trip_fact_key START 1;

CREATE TABLE IF NOT EXISTS Fact_TaxiTrip (
    Trip_Fact_Key           BIGINT PRIMARY KEY DEFAULT nextval('seq_trip_fact_key'),

    -- Khóa ngoại (role-playing: Date, Time, Location)
    Pickup_Date_Key         INTEGER NOT NULL REFERENCES Dim_Date (Date_Key),
    Dropoff_Date_Key        INTEGER NOT NULL REFERENCES Dim_Date (Date_Key),
    Pickup_Time_Key         INTEGER NOT NULL REFERENCES Dim_Time (Time_Key),
    Dropoff_Time_Key        INTEGER NOT NULL REFERENCES Dim_Time (Time_Key),
    PU_Location_Key         INTEGER NOT NULL REFERENCES Dim_Location (Location_Key),
    DO_Location_Key         INTEGER NOT NULL REFERENCES Dim_Location (Location_Key),
    Vendor_Key              INTEGER NOT NULL REFERENCES Dim_Vendor (Vendor_Key),
    RateCode_Key            INTEGER NOT NULL REFERENCES Dim_RateCode (RateCode_Key),
    Payment_Type_Key        INTEGER NOT NULL REFERENCES Dim_PaymentType (Payment_Type_Key),
    Trip_Profile_Key        INTEGER NOT NULL REFERENCES Dim_TripProfile (Trip_Profile_Key),

    -- Degenerate dimension
    store_and_fwd_flag      VARCHAR,

    -- Độ đo tính trong ETL
    trip_count              INTEGER NOT NULL DEFAULT 1,
    trip_duration_sec       INTEGER,

    -- Độ đo gốc
    passenger_count         INTEGER,
    trip_distance           DOUBLE,
    fare_amount             DOUBLE,
    extra                   DOUBLE,
    mta_tax                 DOUBLE,
    tip_amount              DOUBLE,
    tolls_amount            DOUBLE,
    improvement_surcharge   DOUBLE,
    congestion_surcharge    DOUBLE,
    airport_fee             DOUBLE,
    cbd_congestion_fee      DOUBLE,
    total_amount            DOUBLE,

    -- Cờ chất lượng dữ liệu (Non-additive)
    is_outlier_trip         BOOLEAN NOT NULL,
    is_negative_amount      BOOLEAN NOT NULL,
    is_flex_fare            BOOLEAN NOT NULL,

    -- Lineage: file Parquet nguồn. Giúp nạp lại 1 file idempotent
    -- (DELETE WHERE Source_File = ? rồi INSERT trong cùng giao dịch).
    -- Không xuất cột này sang Power BI.
    Source_File             VARCHAR NOT NULL
);

COMMIT;
