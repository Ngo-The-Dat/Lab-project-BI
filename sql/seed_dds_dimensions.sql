-- =====================================================================
-- Nạp sẵn các bảng chiều tĩnh (SCD Type 0) và dòng "Unknown" (-1)
-- Chạy trên warehouse/taxi_dds.duckdb, sau create_dds.sql.
-- Dùng ON CONFLICT DO NOTHING: chạy lại không sinh trùng, không ghi đè (SCD0).
-- Dim_Location chỉ nạp dòng -1 ở đây; 265 zone thật do luồng stage_to_dds_dim nạp.
-- =====================================================================
BEGIN TRANSACTION;

-- ---------------------------------------------------------------------
-- Dim_Date: 2024-01-01 -> 2026-12-31
-- Phủ trọn năm 2026 vì chuyến đón 31/12/2025 có thể trả khách sang 2026,
-- và Power BI time intelligence (SAMEPERIODLASTYEAR, DATEADD) cần lịch
-- liên tục theo năm.
-- ---------------------------------------------------------------------
INSERT INTO Dim_Date
SELECT
    CAST(strftime(d, '%Y%m%d') AS INTEGER)                    AS Date_Key,
    CAST(d AS DATE)                                           AS Full_Date,
    dayofmonth(d)                                             AS Day_Of_Month,
    isodow(d)                                                 AS Day_Of_Week_Num,
    dayname(d)                                                AS Day_Of_Week_Name,
    CASE WHEN isodow(d) >= 6 THEN 'Weekend' ELSE 'Weekday' END AS Is_Weekend,
    month(d)                                                  AS Month_Num,
    monthname(d)                                              AS Month_Name,
    quarter(d)                                                AS Quarter_Num,
    'Q' || quarter(d)                                         AS Quarter_Name,
    year(d)                                                   AS Year
FROM generate_series(DATE '2024-01-01', DATE '2026-12-31', INTERVAL 1 DAY) AS t(d)
ON CONFLICT DO NOTHING;

INSERT INTO Dim_Date VALUES
    (-1, NULL, NULL, NULL, 'Unknown', 'Unknown', NULL, 'Unknown', NULL, 'Unknown', NULL)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- Dim_Time: 0..23 + Unknown
-- ---------------------------------------------------------------------
INSERT INTO Dim_Time
SELECT
    h AS Time_Key,
    h AS Hour_24,
    CASE
        WHEN h BETWEEN 6  AND 11 THEN 'Morning'
        WHEN h BETWEEN 12 AND 17 THEN 'Afternoon'
        WHEN h BETWEEN 18 AND 21 THEN 'Evening'
        ELSE 'Night'
    END AS Time_Of_Day_Bucket,
    CASE
        WHEN h BETWEEN 6  AND 11 THEN 1
        WHEN h BETWEEN 12 AND 17 THEN 2
        WHEN h BETWEEN 18 AND 21 THEN 3
        ELSE 4
    END AS Time_Of_Day_Sort
FROM range(0, 24) AS t(h)
ON CONFLICT DO NOTHING;

INSERT INTO Dim_Time VALUES (-1, NULL, 'Unknown', 99)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- Dim_Location: chỉ dòng -1 (mã không tra được — rule LOCATION_LOOKUP)
-- ---------------------------------------------------------------------
INSERT INTO Dim_Location VALUES
    (-1, NULL, 'Unknown', 'Unknown', 'Unknown', NULL)
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- Dim_Vendor
-- ---------------------------------------------------------------------
INSERT INTO Dim_Vendor VALUES
    ( 1, 1,    'Creative Mobile Technologies'),
    ( 2, 2,    'Curb Mobility'),
    ( 3, 6,    'Myle Technologies'),
    ( 4, 7,    'Helix'),
    (-1, NULL, 'Unknown')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- Dim_RateCode (RatecodeID NULL ở chuyến Flex Fare -> map về 99)
-- ---------------------------------------------------------------------
INSERT INTO Dim_RateCode VALUES
    ( 1, 1,    'Giá tiêu chuẩn'),
    ( 2, 2,    'JFK'),
    ( 3, 3,    'Newark'),
    ( 4, 4,    'Nassau hoặc Westchester'),
    ( 5, 5,    'Giá thỏa thuận'),
    ( 6, 6,    'Đi nhóm'),
    ( 7, 99,   'Null/không xác định'),
    (-1, NULL, 'Mã bất thường')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- Dim_PaymentType
-- ---------------------------------------------------------------------
INSERT INTO Dim_PaymentType VALUES
    ( 1, 0,    'Flex Fare'),
    ( 2, 1,    'Thẻ tín dụng'),
    ( 3, 2,    'Tiền mặt'),
    ( 4, 3,    'Không tính phí'),
    ( 5, 4,    'Tranh chấp'),
    ( 6, 5,    'Không xác định'),
    ( 7, 6,    'Hủy chuyến'),
    (-1, NULL, 'Unknown')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------
-- Dim_TripProfile: 4 x 5 = 20 tổ hợp
-- ---------------------------------------------------------------------
INSERT INTO Dim_TripProfile
SELECT
    p.code * 5 + b.code + 1 AS Trip_Profile_Key,
    p.code                  AS Passenger_Group_Code,
    b.code                  AS Distance_Band_Code,
    p.label                 AS Passenger_Group,
    b.label                 AS Distance_Band
FROM (VALUES
        (0, 'Không xác định (0 khách)'),
        (1, 'Solo passenger (1 khách)'),
        (2, 'Nhóm 2–4 khách'),
        (3, 'Nhóm từ 5 khách trở lên')
     ) AS p(code, label)
CROSS JOIN (VALUES
        (0, '0 dặm (Không hợp lệ)'),
        (1, 'Dưới 2 dặm'),
        (2, 'Từ 2 – 5 dặm'),
        (3, 'Từ 5 – 10 dặm'),
        (4, 'Trên 10 dặm')
     ) AS b(code, label)
ON CONFLICT DO NOTHING;

COMMIT;
