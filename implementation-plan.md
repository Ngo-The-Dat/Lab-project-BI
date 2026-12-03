# Kế hoạch triển khai ETL — NYC Yellow Taxi 2024–2025

Tài liệu chốt luồng ETL **Source → Stage → DDS** trước khi viết code. Các quyết định ở đây đã được nhóm xác nhận ngày 30/11/2026, và đã được rà soát lần cuối trước khi triển khai (mục 11).

---

## 0. Hiện trạng

| Thành phần | Trạng thái |
| :--- | :--- |
| Script tạo CSDL (`sql/`) | ✅ Có `init_metadata`, `extend_metadata`, `create_stage`, `create_dds`, `seed_dds_dimensions` |
| Pipeline Mage `init_warehouse` | ✅ Tạo 2 file DB; `test_warehouse` 9/9 PASS |
| Metadata (`etl.*`) | ✅ Đủ dùng: 4 nguồn, 5 luồng, 6 rule; `test_metadata` PASS (SQL 6/6, Python 4/4) |
| ETL nạp dữ liệu (`etl_taxi`) | ✅ Lượt chạy chính thức xong ngày 03/12/2026: lần 1 nạp đủ 24 file (82 phút), lần 2 không nạp file nào (idempotent). Kết quả ở mục 12 |
| Đối soát, bàn giao DDS (`validate_export`) | ✅ Đối soát PASS toàn bộ; đã xuất `warehouse/dds_export/` cho nhóm dashboard (mục 12) |

**Môi trường**
- Docker + Mage 0.9.79 (`mageai/mageai:latest`, Python 3.10).
- `duckdb==1.5.6`, `geopandas` 1.1.4, `shapely` 2.1.2, `pyarrow` 23.0.0.
- Máy phát triển: 13 GB RAM, thường chỉ trống khoảng 3 GB.
- Máy chạy chính thức: Windows 11, i5-12400F, 32 GB RAM; Docker Desktop (WSL2) được cấp 12 CPU, 15,5 GB RAM; `ETL_MEMORY_LIMIT=8GB`.

**Vị trí dữ liệu**

| File | Nội dung |
| :--- | :--- |
| `warehouse/taxi_stage.duckdb` | Schema `etl` (metadata) và schema `stage` |
| `warehouse/taxi_dds.duckdb` | Star Schema: 7 Dim + `Fact_TaxiTrip` (PK + 10 FK) |

---

## 1. Metadata

### 1.1. Các bảng và vai trò

| Bảng | Vai trò trong ETL |
| :--- | :--- |
| `etl.metadata` | Mốc `lset` / `cet` theo từng nguồn. Mỗi luồng đặt `cet = now()` **khi bắt đầu chạy luồng đó**, và đặt `lset = cet` khi chạy thành công. |
| `etl.loaded_files` | Nhận diện file theo `(source_name, source_file)` và SHA-256. Ghi **cùng giao dịch** với dữ liệu stage. |
| `etl.data_flow` | 5 luồng (bảng bên dưới). |
| `etl.dq_rule` | 6 quy tắc chất lượng dữ liệu. Logic viết thẳng trong SQL; `rule_code` dùng để ghi log. |
| `etl.event_log` | `started` / `success` / `failed` / `warning` theo luồng và rule, kèm `rows_affected`. |

| Luồng (`flow_code`) | Nguồn | Đích | Kiểu nạp | Rule áp dụng |
| :--- | :--- | :--- | :--- | :--- |
| `lookup_to_stage` | `taxi_zone_lookup` | `stage.stg_taxi_zone_lookup` | `full_refresh` | — |
| `boundary_to_stage` | `taxi_zone_boundary` | `stage.stg_taxi_zone_boundary` | `full_refresh` | — |
| `trip_to_stage` | `yellow_taxi_trips` | `stage.stg_yellow_taxi_trips` | `file_incremental` | `TRIP_PERIOD`, `PASSENGER_UNKNOWN`, `TRIP_OUTLIER`, `NEGATIVE_AMOUNT` |
| `stage_to_dds_dim` | `stage` | `dds.Dim_Location` | `full_refresh` | — |
| `stage_to_dds_fact` | `stage` | `dds.Fact_TaxiTrip` | `file_incremental` | `LOCATION_LOOKUP`, `DUPLICATE_TRIP` |

**Cách dùng `lset` / `cet`**
- Ba nguồn file (`yellow_taxi_trips`, `taxi_zone_lookup`, `taxi_zone_boundary`): file nguồn không có cột thời gian thay đổi, nên hệ thống nhận diện file bằng SHA-256. Ở các nguồn này `lset`/`cet` **chỉ ghi lại mốc trích xuất**, không dùng để lọc.
- Nguồn `stage`: `lset`/`cet` **dùng để lọc thật**, tức lấy các file có `loaded_files.loaded_at ∈ (lset, cet]` (mô hình LSET/CET).

### 1.2. Thay đổi metadata đã thực hiện

1. Thêm dòng `'stage'` vào `etl.metadata`. Đây là nguồn của `stage_to_dds_fact`.
2. Tách `stage_to_dds` thành `stage_to_dds_dim` (`full_refresh`) và `stage_to_dds_fact` (`file_incremental`). Hai rule `LOCATION_LOOKUP` và `DUPLICATE_TRIP` chuyển sang luồng fact.
3. Sửa các test cho khớp: 4 nguồn, 5 luồng. `taxi_stage.duckdb` đã được tạo lại; lúc đó file chưa có dữ liệu.

### 1.3. Quyết định đã chốt

| # | Vấn đề | Quyết định |
| :---: | :--- | :--- |
| D1 | Theo dõi file nào đã nạp sang DDS | Dùng LSET/CET của nguồn `'stage'` trên `loaded_files.loaded_at` |
| D2 | Cùng đường dẫn nhưng SHA-256 đổi (Report 5.3) | **Tự động nạp lại**: thay dòng stage của file, cập nhật `loaded_files` (`loaded_at` mới), ghi `warning`. `stage_to_dds_fact` tự thay dữ liệu Fact của file đó. |
| D3 | Gộp vendor 6, 7 thành "Other" (Report Q4) | DDS giữ nguyên; người làm dashboard gộp trong **Power BI** (ghi trong ghi chú bàn giao) |
| D4 | Stage tạm thời hay lâu dài | **Lâu dài** (giữ khoảng 90 triệu dòng) để chạy lại `stage_to_dds_fact` mà không đọc lại Parquet |
| D5 | Giá trị `'N/A'` trong lookup | `Borough` và `Service_Zone` đổi `'N/A'` → `'Unknown'`. `Zone` giữ nguyên (`'N/A'`, `'Outside of NYC'`). |
| D6 | `RatecodeID` NULL | Map về mã `99` (Null/không xác định) |
| D7 | Tách luồng sang DDS | `stage_to_dds_dim` (full refresh) và `stage_to_dds_fact` (incremental) |
| D8 | Report mục 2 ("Data sau khi làm sạch") liệt kê cột stage khác thiết kế đang dùng | **Giữ thiết kế hiện tại**; nhóm sửa Report. Ngày/giờ/buổi lấy từ `Dim_Date`/`Dim_Time`; borough lấy từ `Dim_Location`; thời lượng là `trip_duration_sec` (giây); `distance_band` theo `Dim_TripProfile`; `tip_pct` không tính trong ETL mà để measure DAX (ghi chú bàn giao) |
| D9 | Chuyến Flex Fare có `congestion_surcharge`, `airport_fee`, `store_and_fwd_flag` NULL | **Giữ NULL** ở stage và Fact (giá trọn gói, không tách phí); SUM bỏ qua NULL nên tổng không đổi. Ghi vào ghi chú bàn giao |

---

## 2. Số liệu đo trên 24 file (chạy trong container)

| Kiểm tra | Kết quả | Hệ quả cho ETL |
| :--- | :--- | :--- |
| Tổng dòng / trong kỳ 2024–2025 | 89.892.322 / 89.892.263 | `TRIP_PERIOD` loại 59 dòng |
| Trùng hoàn toàn trên 20 cột | 5 dòng, đều trong cùng file; 0 giữa các file | `DUPLICATE_TRIP` chỉ cần khử trùng **trong từng file** → Fact dự kiến có **89.892.258** dòng |
| Ngày trả ngoài `Dim_Date` (2024-01-01 → 2026-12-31) | 0 | Khóa `-1` chỉ là lưới an toàn |
| Mã Vendor / RateCode / Payment / Location lạ | 0 | Như trên |
| `RatecodeID` NULL | 15.703.126 = đúng số chuyến Flex Fare | Áp dụng D6 |
| Chuyến nằm trong file của tháng khác | 575 (+59 ngoài kỳ = 634, khớp Report) | Gán tháng theo `tpep_pickup_datetime` |
| Shapefile | 263 polygon hợp lệ; geopandas đổi EPSG:2263 → 4326 tốt | Lưu WKT trong stage và DDS |
| PK + FK trên Fact (đo 2,96 triệu dòng) | 7,1 s, so với 0,6 s khi không có ràng buộc | Nạp cả 90 triệu dòng ước tính vài phút; RAM cần đo (mục 7) |

---

## 3. Tổng quan pipeline

Dùng pipeline Mage `etl_taxi` để nạp dữ liệu. Các block nối thành **chuỗi tuần tự**, không rẽ nhánh, vì Mage có thể chạy song song các block cùng cấp, mà nhiều tiến trình cùng ghi một file DuckDB sẽ tranh nhau lock.

```text
prepare → lookup_to_stage → boundary_to_stage → trip_to_stage
        → stage_to_dds_dim → stage_to_dds_fact → finalize
```

Pipeline riêng `validate_export` (`validate_etl → export_dds`) chạy **sau** `etl_taxi`: đối soát (mục 8) rồi xuất DDS cho nhóm dashboard (mục 9). Không chạy hai pipeline cùng lúc.

Tên block trùng với `flow_code` (trừ `prepare` và `finalize`). Chạy lại bao nhiêu lần cũng không sinh trùng (idempotent).

**Nguyên tắc chung**
- **Hàm dùng chung** đặt trong `lab_project_bi/utils/etl.py`:
  - mở kết nối, SHA-256, ghi log;
  - context manager `flow_run`: đầu luồng đặt `cet`, ghi `started`; cuối luồng đặt `lset = cet`, ghi `success` với thông điệp bắt đầu bằng `FLOW_DONE` ("Hoàn tất — "); khi lỗi thì ROLLBACK, ghi `failed`, raise.

  Block import bằng `from lab_project_bi.utils.etl import ...`; image đã có `PYTHONPATH=/home/src`.
- **Mỗi block tự mở và đóng kết nối** bằng `with duckdb.connect(...)` để giải phóng lock file ngay.
- **Cấu hình DuckDB cho mọi kết nối ETL:**
  - `memory_limit` lấy từ biến môi trường `ETL_MEMORY_LIMIT` (khai báo trong `docker-compose.yml`, mặc định `4GB`, cần ~7GB RAM trống; 2GB không đủ cho chỉ mục PK + 10 FK của Fact, xem mục 7).
  - `temp_directory = '/home/src/warehouse/tmp'`
  - `preserve_insertion_order = false`
- **Một giao dịch chỉ ghi một file DuckDB.** Dữ liệu và metadata của stage đi chung một giao dịch. Dữ liệu DDS commit trước, rồi mới ghi log vào `etl` trong giao dịch riêng.
- **Khi lỗi:** ROLLBACK, ghi `failed` vào `event_log` trong giao dịch riêng, rồi `raise` để Mage đánh dấu block thất bại. `lset` không được cập nhật, nên lượt sau làm tiếp từ chỗ dừng.
- **`run_id`:** `prepare` tạo ra; mỗi block nhận từ block trước (output của upstream) rồi truyền tiếp xuống.

---

## 4. Phần 1 — Chuẩn bị (`prepare`)

1. Chạy lại 5 script trong `sql/` (an toàn khi chạy lại), để pipeline tự chạy được cả khi chưa chạy `init_warehouse`.
2. Tạo thư mục `warehouse/tmp`.
3. Sinh `run_id` (`uuid`) và trả về `{run_id}`.

**Không** đặt `cet` ở bước này. Nếu đặt `cet` cho nguồn `stage` ở đây, các file được nạp vào stage sau đó trong cùng lượt sẽ có `loaded_at > cet`, và Fact sẽ không nhận được file nào.

---

## 5. Phần 2 — Source → Stage (`taxi_stage.duckdb`)

### 5.1. Khung xử lý chung

```text
flow_run(source, flow) mở:  cet = now(); event_log 'started'
với mỗi file:
    sha = SHA-256(file)                       # đọc theo khối 1 MB
    prev = loaded_files[source, relative_path]
    nếu prev.sha == sha   → bỏ qua
    ngược lại:
        BEGIN
          DELETE stage (full refresh: toàn bảng; nạp lại D2: WHERE source_file = path)
          INSERT INTO stage ... SELECT ... FROM nguồn
          INSERT loaded_files ... ON CONFLICT DO UPDATE SET file_sha256, loaded_at = now(), rows_loaded
        COMMIT
        event_log: success (+ warning 'nạp lại do SHA đổi' nếu D2) + warning theo rule
    khi lỗi → ROLLBACK, log failed, raise
flow_run đóng: lset = cet; event_log 'success' "Hoàn tất — ..." (rows_affected = tổng số dòng đã nạp trong lượt)
```

### 5.2. `lookup_to_stage` (full refresh)

- **Nguồn:** `dataset/taxi+_zone_lookup.csv`.
- **Đọc:** `read_csv(..., all_varchar = true)` rồi ép `LocationID` sang INTEGER. Giữ nguyên chuỗi `'N/A'`, không biến thành NULL.
- **Đích:** `stage.stg_taxi_zone_lookup`, 265 dòng.

### 5.3. `boundary_to_stage` (full refresh)

- **Nguồn:** `dataset/taxi_zones/taxi_zones.shp`. SHA-256 tính trên nội dung `.shp` nối với `.dbf` (hình học và thuộc tính).
- **Đọc:** `geopandas.read_file` → `to_crs(4326)` → `geometry.to_wkt()`. Chỉ giữ `LocationID`, `zone`, `borough`, `geometry_wkt`.
- **Ghi:** đổi sang DataFrame thường rồi `INSERT ... SELECT FROM df` (DuckDB đọc DataFrame trực tiếp). Bảng đích `stage.stg_taxi_zone_boundary`, 263 dòng.

### 5.4. `trip_to_stage` (nạp tăng dần theo file)

- **Nguồn:** 24 file `dataset/Yellow Taxi Trip Record Data/{2024,2025}/*.parquet`, xử lý theo thứ tự tên.
- **`source_file`:** đường dẫn tương đối so với `dataset/`.
- **Đích:** `stage.stg_yellow_taxi_trips`.

**Phép biến đổi** (một câu `INSERT ... SELECT` trên `read_parquet(?)`):

| Cột stage | Cách tính |
| :--- | :--- |
| 20 cột gốc | Giữ nguyên; `Airport_fee` → `airport_fee`; `cbd_congestion_fee` = `0` nếu file không có cột này (năm 2024) |
| `trip_duration_sec` | `epoch(dropoff) - epoch(pickup)` |
| `speed_mph` | `trip_distance / (trip_duration_sec / 3600.0)`; NULL nếu `trip_duration_sec <= 0` |
| `passenger_group_code` | NULL hoặc 0 → 0; 1 → 1; 2–4 → 2; ≥ 5 → 3 |
| `distance_band_code` | ≤ 0 → 0; (0; 2) → 1; [2; 5) → 2; [5; 10) → 3; ≥ 10 → 4 |
| `is_flex_fare` | `payment_type = 0` |
| `is_outlier_trip` | Điều kiện của `TRIP_OUTLIER` |
| `is_negative_amount` | `fare_amount < 0 OR total_amount < 0` |
| `source_file` | Đường dẫn tương đối |

- **Lọc:** `WHERE tpep_pickup_datetime >= '2024-01-01' AND < '2026-01-01'` (`TRIP_PERIOD`).
- **Nhận biết file có cột `cbd_congestion_fee`:** dùng `DESCRIBE SELECT * FROM read_parquet(?)` trước khi nạp.

**Ghi log mỗi file** (`flow_code = 'trip_to_stage'`):
- `success`: `rows_affected` = số dòng đã nạp.
- `warning` cho từng rule, chỉ ghi khi số dòng > 0:
  - `TRIP_PERIOD`: số dòng bị loại, tính bằng tổng dòng file trừ số dòng đã nạp.
  - `PASSENGER_UNKNOWN`: số dòng có `passenger_group_code = 0`.
  - `TRIP_OUTLIER`: số dòng có `is_outlier_trip`.
  - `NEGATIVE_AMOUNT`: số dòng có `is_negative_amount`.

---

## 6. Phần 3 — Stage → DDS (`taxi_dds.duckdb`)

Mở kết nối vào `taxi_stage.duckdb`, rồi `ATTACH 'taxi_dds.duckdb' AS dds`. Các giao dịch nạp chỉ ghi vào `dds`; log ghi vào `etl` sau khi commit.

### 6.1. `stage_to_dds_dim` (full refresh, SCD1 cho `Dim_Location`)

Các Dim tĩnh khác đã được seed sẵn (SCD0), nên chỉ `Dim_Location` cần nạp:

```sql
INSERT INTO dds.Dim_Location
SELECT l.LocationID AS Location_Key, l.LocationID,
       l.Zone,
       CASE WHEN l.Borough IN ('N/A', 'Unknown') THEN 'Unknown' ELSE l.Borough END,
       CASE WHEN l.service_zone = 'N/A' THEN 'Unknown' ELSE l.service_zone END,
       b.geometry_wkt
FROM stage.stg_taxi_zone_lookup l
LEFT JOIN stage.stg_taxi_zone_boundary b USING (LocationID)
ON CONFLICT (Location_Key) DO UPDATE SET
    Zone_Name = excluded.Zone_Name, Borough_Name = excluded.Borough_Name,
    Service_Zone = excluded.Service_Zone, Geometry_Polygon = excluded.Geometry_Polygon;
```

- **Kết quả:** 265 dòng, cộng dòng `-1` đã seed sẵn. Hai mã 264 và 265 có `Geometry_Polygon = NULL`.
- **Log:** `started` và `success` của `stage_to_dds_dim`. Luồng này không dùng `lset`/`cet`.

### 6.2. `stage_to_dds_fact` (nạp tăng dần theo LSET/CET)

`flow_run(con, run_id, 'stage_to_dds_fact', 'stage')` đặt `cet = now()` **lúc này**, tức sau khi `trip_to_stage` đã xong.

**Chọn file cần xử lý:**
```sql
SELECT source_file FROM etl.loaded_files
WHERE source_name = 'yellow_taxi_trips'
  AND loaded_at >  coalesce((SELECT lset FROM etl.metadata WHERE source_name = 'stage'), '-infinity')
  AND loaded_at <= (SELECT cet  FROM etl.metadata WHERE source_name = 'stage')
ORDER BY source_file;
```

**Mỗi file một giao dịch trên DDS:**
1. Xóa dữ liệu cũ của file: `DELETE FROM dds.Fact_TaxiTrip WHERE Source_File = ?`.
2. Chèn lại bằng `INSERT INTO dds.Fact_TaxiTrip (...) SELECT ...`. `Trip_Fact_Key` lấy từ sequence.
   - **Khử trùng (`DUPLICATE_TRIP`):** `SELECT DISTINCT` trên các cột stage của file đó.
   - **Tra surrogate key bằng LEFT JOIN, không tra được thì `-1`:**

     | Khóa trên Fact | Cách tra |
     | :--- | :--- |
     | `Pickup_Date_Key`, `Dropoff_Date_Key` | `Dim_Date` theo `CAST(datetime AS DATE)` |
     | `Pickup_Time_Key`, `Dropoff_Time_Key` | `hour(datetime)`; khớp trực tiếp với `Dim_Time` 0–23 |
     | `PU_Location_Key`, `DO_Location_Key` | `Dim_Location.LocationID`; không tra được → `-1` (`LOCATION_LOOKUP`) |
     | `Vendor_Key` | `Dim_Vendor.VendorID` |
     | `RateCode_Key` | `Dim_RateCode.RatecodeID`, sau khi đổi NULL → 99 (D6) |
     | `Payment_Type_Key` | `Dim_PaymentType.payment_type` |
     | `Trip_Profile_Key` | `Dim_TripProfile` theo `(passenger_group_code, distance_band_code)` |

   - **Độ đo và cờ:** chép từ stage; `trip_count = 1`; `Source_File = source_file`.
3. COMMIT, rồi ghi log ở file stage:
   - `success` kèm số dòng Fact.
   - `warning DUPLICATE_TRIP` kèm số dòng trùng đã bỏ, nếu > 0.
   - `warning LOCATION_LOOKUP` kèm số dòng phải dùng `-1`, nếu > 0.

Xử lý xong tất cả file thì `flow_run` đặt `lset = cet` cho nguồn `'stage'`.

**Vì sao chạy lại an toàn:** nếu lỗi xảy ra giữa chừng, `lset` chưa được cập nhật. Lượt sau sẽ xử lý lại các file đó, và bước `DELETE` theo `Source_File` bảo đảm không bị trùng.

### 6.3. `finalize`

Trả về một bảng tóm tắt của `run_id` cho giao diện Mage (cột `muc`, `doi_tuong`, `chi_tiet`, `gia_tri`):
- số dòng của từng bảng stage và DDS;
- mỗi luồng: kết quả (`success` / `failed` / `dừng giữa chừng`), số dòng, số file, số cảnh báo, thời gian;
- tổng `rows_affected` của các warning theo rule (cộng theo file nên không trùng).

Block này **không ghi** vào `event_log`, vì không có luồng nào đại diện cho cả lượt chạy.

Lưu ý khi tổng hợp log: mỗi luồng ghi `success` cho từng file **và** một `success` tổng kết của luồng. Dòng tổng kết có message bắt đầu bằng `"Hoàn tất — "` (hằng `FLOW_DONE` trong `utils/etl.py`), nhờ đó:
- số dòng của luồng lấy từ dòng tổng kết, không cộng trùng với `success` từng file;
- luồng không có dòng tổng kết và không có `failed` được báo là **dừng giữa chừng**: tiến trình bị kill, hoặc DuckDB hết bộ nhớ tới mức không ghi nổi log `failed`. Khi đó `flow_run` vẫn ném lỗi gốc ra cho Mage.

---

## 7. Rủi ro và cách xử lý

| Rủi ro | Cách xử lý |
| :--- | :--- |
| Chỉ mục của PK + 10 FK trên khoảng 90 triệu dòng Fact (DuckDB **tự tạo** một chỉ mục ART cho mỗi cột FK) | **Đã đo trên máy 13 GB (30/11/2026):** thời gian nạp mỗi file tăng tuyến tính theo kích thước Fact (32 s ở file 2 → 142 s ở file 14). Với `memory_limit = 2GB`, DuckDB hết bộ nhớ ở khoảng 46 triệu dòng; nạp lại 1 file khi Fact đã lớn mất khoảng 185 s. Ước tính cho đủ 24 file: hơn 1 giờ, file DDS 17–25 GB. **Nhóm quyết định giữ PK + FK** và chạy trên máy mạnh hơn: đặt `ETL_MEMORY_LIMIT` lớn (khoảng 8 GB trở lên nếu máy có ≥ 16 GB RAM trống) khi khởi động container. |
| Hết RAM toàn máy (đã xảy ra 30/11/2026: `memory_limit` lớn hơn RAM còn trống, máy phải dùng swap, kernel kill app khác) | `memory_limit` phải nhỏ hơn RAM trống (hiện 4GB, cần khoảng 7 GB trống: đóng bớt ứng dụng trước khi chạy). Mọi truy vấn kiểm tra trên host cũng phải đặt `memory_limit` (mặc định DuckDB dùng tới 80% RAM) |
| Thời gian nạp Fact dài do 10 FK | Nạp theo file để tiến độ hiện rõ và dừng ở đâu chạy tiếp ở đó; ghi lại thời gian thực tế vào báo cáo |
| Lock file DuckDB | Pipeline chạy tuần tự; mỗi block tự đóng kết nối; không mở file `.duckdb` bằng công cụ khác khi pipeline đang chạy |
| File `.duckdb` thuộc quyền root (container chạy bằng root) | Xóa hoặc dọn trong container (`docker exec`), hoặc dùng `sudo` trên host |

---

## 8. Kiểm thử

**Trong quá trình phát triển**
- Chạy thử với 1–2 file (ví dụ 2024-01, 2025-01) trước khi chạy đủ 24 file.
- Chạy pipeline 2 lần liên tiếp: lần 2 phải bỏ qua mọi file, `stage_to_dds_fact` không xử lý file nào, số dòng không đổi.
- Giả lập file đổi SHA bằng cách sửa SHA trong `loaded_files`: file đó phải được nạp lại vào stage và Fact, Fact không bị trùng.

**Sau khi nạp đủ** — block `validate_etl` (pipeline `validate_export`). Block tự tính lại từ Parquet và stage, **không dựa vào `event_log`**, và theo từng file. Có mục FAIL thì block báo lỗi, Mage dừng và không xuất dữ liệu:
- **Đối soát số dòng:**
  - Số dòng Parquet (89.892.322) = số dòng stage (89.892.263) + 59 dòng bị `TRIP_PERIOD` loại, khớp với log.
  - Số dòng stage − 5 dòng trùng = số dòng Fact (89.892.258), đối chiếu theo từng file.
- **Đối soát tiền:** `SUM(total_amount)` ở stage và Fact chênh nhau đúng phần của 5 dòng trùng.
- **Khóa:** `Trip_Fact_Key` không trùng; không có khóa mồ côi trên cả 10 FK (FK đã chặn, test kiểm tra lại); `Dim_Location` có 266 dòng.
- **Đủ file:** mọi Parquet trên đĩa đều có trong `loaded_files` và trong Fact; `lset = cet` của nguồn `stage` (luồng Fact đã chạy hết).
- **Cờ chất lượng:** số chuyến bị gắn cờ xấp xỉ số liệu profiling trong Report mục 1.1. Report tính trên cả 59 chuyến ngoài kỳ, nên có thể lệch nhẹ.
- **Log của file nạp lại (D2):** log của lần nạp cũ vẫn còn trong `event_log`, nên đối soát theo log phải lấy lần nạp **mới nhất** của mỗi file (khớp `loaded_files.loaded_at`).

**Kết quả đối soát stage (30/11/2026, sau ý 3):** stage 89.892.263 dòng = `loaded_files`; `TRIP_PERIOD` 59; `PASSENGER_UNKNOWN` 16.364.542; `TRIP_OUTLIER` 3.056.560; `NEGATIVE_AMOUNT` 3.587.478; Flex Fare 15.703.126; 5 dòng trùng trong file. Từng thành phần rule khớp Report (chỉ lệch 1–5 dòng thuộc 59 chuyến ngoài kỳ).

---

## 9. Phần 4 — Bàn giao DDS cho nhóm dashboard (sau ETL)

Phạm vi của phần ETL dừng ở đây. Dashboard Power BI do thành viên khác làm.

**ETL giao** (thư mục `warehouse/dds_export/`):
1. Mỗi bảng Dim và `Fact_TaxiTrip` một file Parquet (`COPY ... TO`). Fact bỏ cột `Source_File`.
2. `taxi_zones.topojson`: ranh giới 263 zone, hệ WGS84, object `taxi_zones`, mỗi vùng mang thuộc tính `LocationID`, `Zone`, `Borough`, `Service_Zone` để nối với `Dim_Location`. Shape Map của Power BI chỉ nhận TopoJSON.
   - **Không thêm gói mới:** TopoJSON được viết trực tiếp bằng `shapely` (đã có trong image). Mỗi vòng ranh giới là một arc riêng, không gộp cạnh chung giữa các zone: đúng định dạng, file lớn hơn chút.
   - Ranh giới được đơn giản hóa với sai số 0,0001 độ (khoảng 10 m). Kết quả thử: file 357 KB, diện tích từng zone lệch tối đa khoảng 3% so với shapefile gốc, geopandas đọc lại đủ 263 zone hợp lệ.
3. `README.md` ghi chú cho người dùng dữ liệu:
   - quan hệ giữa Fact và từng Dim, gồm các Dim đóng nhiều vai trò (Date, Time, Location dùng cho cả đón và trả);
   - lọc dòng `-1` của `Dim_Date` trước khi *Mark as date table*;
   - *Sort by column*: `Time_Of_Day_Bucket` theo `Time_Of_Day_Sort`;
   - ý nghĩa dòng `-1` (Unknown) ở các Dim và 3 cờ chất lượng trên Fact;
   - gợi ý gộp vendor 6, 7 thành "Other" (D3);
   - chuyến Flex Fare có `congestion_surcharge`, `airport_fee`, `store_and_fwd_flag` NULL vì là giá trọn gói (D9);
   - `trip_duration_sec` tính bằng giây; `tip_pct` nên là measure DAX = tổng tip / tổng `fare_amount`, chỉ với `payment_type = 1` và loại chuyến `is_outlier_trip` (Report mục xử lý làm sạch), không tính trung bình các tỉ lệ (D8);
   - số dòng từng bảng tại thời điểm xuất, để đối chiếu sau khi nạp vào Power BI.

---

## 10. Thứ tự thực hiện

1. Viết `utils/etl.py` và block `prepare`.
2. Viết `lookup_to_stage`, `boundary_to_stage`; test.
3. Viết `trip_to_stage`; test với 1–2 file, rồi chạy đủ 24 file.
4. Viết `stage_to_dds_dim`, `stage_to_dds_fact`; test với 1–2 file, rồi chạy đủ; đo RAM và thời gian.
5. Viết `finalize`, chạy toàn bộ pipeline 2 lần để kiểm tra idempotent. *(Đã viết và kiểm tra logic; chạy 2 lần sẽ làm ở lượt chạy chính thức trên máy mạnh hơn.)*
6. Viết `validate_etl` và phần bàn giao (xuất Parquet, TopoJSON, ghi chú). *(Đã viết: pipeline `validate_export` gồm `validate_etl → export_dds`. Đã thử trên warehouse tạm với 1 file Parquet: chạy 2 lượt ETL để kiểm tra idempotent, đối soát PASS, xuất đủ tệp; làm hỏng Fact thì đối soát báo FAIL.)*
7. **Lượt chạy chính thức** (máy mạnh hơn, `memory_limit` lớn) — *đã xong ngày 03/12/2026, kết quả ở mục 12*: xóa 2 file DB, chạy pipeline `etl_taxi` cho dữ liệu và `event_log` sạch (bỏ log của các lần chạy thử), chạy `etl_taxi` lần 2 để kiểm tra idempotent (`finalize` phải báo 0 file), rồi chạy pipeline `validate_export`. Lệnh cụ thể xem `README.md`.
   - Chuẩn bị: chép cả thư mục `dataset/` (~1,5 GB); build image Docker; khởi động bằng `ETL_MEMORY_LIMIT=8GB docker compose up -d --build`; nếu dùng Docker Desktop thì RAM cấp cho VM phải lớn hơn `ETL_MEMORY_LIMIT` vài GB.
   - Xóa cả `*.duckdb` **và** `*.duckdb.wal` trong `warehouse/` (WAL cũ có thể bị áp vào file mới), xóa `warehouse/tmp/`. Không cần chạy `init_warehouse` riêng: `prepare` tự tạo lại 2 file DB.
   - Chạy pipeline trọn vẹn (trigger hoặc `mage run lab_project_bi etl_taxi`), không chạy lẻ từng block trong editor (block lẻ dùng lại `run_id` cũ), không chạy hai pipeline cùng lúc.

---

## 11. Rà soát lần cuối — các điểm đã sửa so với bản trước

| # | Vấn đề phát hiện | Cách sửa |
| :---: | :--- | :--- |
| R1 | `prepare` đặt `cet` cho nguồn `stage` trước khi `trip_to_stage` chạy, nên ở lượt đầu các file nạp vào stage có `loaded_at > cet` và Fact không nhận được file nào | Mỗi luồng tự đặt `cet` khi bắt đầu (`flow_run`) |
| R2 | Sơ đồ cũ rẽ nhánh 3 block nạp stage; Mage có thể chạy song song và các tiến trình tranh lock DuckDB | Nối thành chuỗi tuần tự |
| R3 | `finalize` định ghi `success` cho cả lượt chạy, nhưng `event_log.flow_code` bắt buộc là luồng có thật | `finalize` chỉ trả về bảng tóm tắt |
| R4 | SHA của shapefile chỉ tính trên `.shp`, bỏ sót thay đổi thuộc tính trong `.dbf` | Tính trên nội dung `.shp` + `.dbf` |
| R5 | Một luồng `stage_to_dds` mang hai kiểu nạp khác nhau | Tách thành `stage_to_dds_dim` / `stage_to_dds_fact` (D7) |

---

## 12. Kết quả lượt chạy chính thức (03/12/2026)

Chạy trên máy Windows (mục 0), bắt đầu từ `warehouse/` trống. Trước khi chạy đã thử DuckDB trên thư mục `warehouse/` gắn từ ổ Windows vào container: ghi, khóa file và tốc độ nạp đều ổn (3,48 triệu dòng vào bảng PK + 2 FK mất 7,6 s, so với 10,7 s trên ổ trong container).

**`etl_taxi` lần 1** — `run_id` `20261203T145023Z-0e0ede41`, 82 phút, cả 5 luồng `success`:

| Luồng | Kết quả | Thời gian |
| :--- | :--- | ---: |
| `lookup_to_stage` | 265 dòng | 0,0 s |
| `boundary_to_stage` | 263 polygon | 0,4 s |
| `trip_to_stage` | 24 file, 89.892.263 dòng | 58 s |
| `stage_to_dds_dim` | 265 zone (`Dim_Location` 266 dòng, gồm dòng `-1`) | 0,1 s |
| `stage_to_dds_fact` | 24 file, 89.892.258 dòng | 81 phút |

- Cảnh báo theo rule: `TRIP_PERIOD` 59; `DUPLICATE_TRIP` 5 (4 file); `PASSENGER_UNKNOWN` 16.364.542; `TRIP_OUTLIER` 3.056.560; `NEGATIVE_AMOUNT` 3.587.478; không có `LOCATION_LOOKUP`. Khớp số liệu mục 2 và kết quả đối soát stage ở mục 8.
- Với `memory_limit = 8GB` không hết bộ nhớ (tiến trình dùng khoảng 6,6 GB). Gần như toàn bộ thời gian là nạp Fact, đúng như dự đoán ở mục 7.
- Dung lượng: `taxi_dds.duckdb` 21,1 GB, `taxi_stage.duckdb` 3,3 GB.

**`etl_taxi` lần 2** — `run_id` `20261203T162953Z-1bb4ab62`, khoảng 10 s: lookup và boundary bỏ qua (SHA không đổi), `trip_to_stage` bỏ qua 24 file, `stage_to_dds_fact` nạp 0 file; số dòng mọi bảng không đổi → **idempotent**.

**`validate_export`** — mọi mục **PASS**:

| Kiểm tra | Kết quả |
| :--- | :--- |
| 24 file có trong stage và trong Fact; `lset = cet` của nguồn `stage` | PASS |
| Từng file: Parquet trong kỳ = stage = `loaded_files`; stage khử trùng = Fact; tiền khớp | PASS (0 file lệch) |
| `TRIP_PERIOD` 59; `DUPLICATE_TRIP` 5 | PASS |
| `Trip_Fact_Key` không trùng; 0 khóa mồ côi trên 10 FK; `Dim_Location` 266 dòng | PASS |
| Parquet / stage / Fact | 89.892.322 / 89.892.263 / 89.892.258 |
| Fact dùng khóa `-1` | 0 |
| Cờ trên Fact: outlier / tiền âm / Flex Fare | 3.056.557 / 3.587.478 / 15.703.126 |

Cờ outlier trên Fact ít hơn stage 3 dòng vì 3 trong 5 dòng trùng bị khử có gắn cờ outlier.

**Bàn giao** `warehouse/dds_export/`: 7 Parquet Dim, `Fact_TaxiTrip.parquet` (1,08 GB, không có `Source_File`), `taxi_zones.topojson` (263 zone, 0,35 MB), `README.md`.

**Lưu ý khi chạy trên Windows**
- PowerShell không nhận cú pháp `ETL_MEMORY_LIMIT=8GB docker compose ...`; dùng `$env:ETL_MEMORY_LIMIT='8GB'; docker compose up -d --build`.
- Từ Git Bash, `docker exec -w /home/src ...` bị đổi đường dẫn thành đường dẫn Windows; thêm `MSYS_NO_PATHCONV=1` hoặc dùng `bash -c 'cd /home/src && ...'`.
- Chạy nền bằng `docker exec -d ... > warehouse/<log> 2>&1` để đóng cửa sổ terminal không dừng tiến trình; tắt chế độ ngủ của máy trong lúc chạy.
- Log của `mage run` chỉ in kết quả khi xong; theo dõi tiến độ qua kích thước `taxi_dds.duckdb`.
