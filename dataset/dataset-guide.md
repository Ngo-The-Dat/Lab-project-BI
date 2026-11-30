# Hướng dẫn & Mô tả Chi tiết Dataset (NYC TLC Yellow Taxi 2024–2025)

Tài liệu này mô tả toàn bộ cấu trúc, ý nghĩa và đặc điểm kỹ thuật của các thành phần trong thư mục `dataset/`, phục vụ cho việc thiết kế ETL, Data Warehouse và phân tích BI.

---

## Tổng quan cấu trúc thư mục

```text
dataset/
├── dataset-guide.md                        # Tài liệu hướng dẫn này
├── taxi+_zone_lookup.csv                   # Bảng tra cứu 265 phân vùng taxi NYC
├── Yellow Taxi Trip Record Data/           # Dữ liệu chuyến đi chính (Parquet, 2024–2025)
│   ├── 2024/
│   │   ├── main.py                         # Script Python mẫu đọc file Parquet
│   │   └── yellow_tripdata_2024-01..12.parquet
│   └── 2025/
│       └── yellow_tripdata_2025-01..12.parquet
├── taxi_zones/                             # Bộ ESRI Shapefile ranh giới 263 phân vùng (Polygon)
│   ├── taxi_zones.shp
│   ├── taxi_zones.dbf
│   ├── taxi_zones.shx
│   ├── taxi_zones.prj
│   └── taxi_zones.cpg
├── example_dataset/                        # Dữ liệu mẫu xuất sang Excel (.xlsx)
│   ├── yellow_tripdata_2024_01_5000.xlsx
│   ├── taxi+_zone_lookup.xlsx
│   └── taxi_zones.xlsx
└── explanation/                            # Tài liệu từ điển dữ liệu & đặc tả cấu trúc
    ├── data_dictionary_trip_records_yellow.pdf
    ├── trip_records_yellow_vi.md
    └── Cấu trúc dataset.pdf
```

---

## 1. Bảng tra cứu phân vùng gốc: `taxi+_zone_lookup.csv`

- **Đường dẫn:** [`taxi+_zone_lookup.csv`](./taxi+_zone_lookup.csv) (`12.065` bytes)
- **Ý nghĩa:** Bảng danh mục ánh xạ mã định danh vùng taxi (`LocationID`) sang quận (`Borough`), tên khu vực (`Zone`) và loại vùng dịch vụ (`service_zone`) tại New York City. Đây là nguồn dữ liệu chính để xây dựng bảng chiều không gian (`DimZone`) và giải mã cho `PULocationID` / `DOLocationID`.
- **Mô tả chi tiết:**
  - Gồm **265 bản ghi dữ liệu** (`LocationID` từ `1` đến `265`) và 1 dòng tiêu đề.
  - **4 cột:**
    - `LocationID`: Mã định danh duy nhất của phân vùng taxi (`1`–`265`).
    - `Borough` (8 giá trị): `Bronx`, `Brooklyn`, `EWR`, `Manhattan`, `Queens`, `Staten Island`, `Unknown`, `N/A`.
    - `Zone`: Tên khu vực cụ thể (ví dụ: `Newark Airport`, `Alphabet City`, `Yorkville West`, ...).
    - `service_zone` (5 giá trị): `Yellow Zone`, `Boro Zone`, `Airports`, `EWR`, `N/A`.
  - **2 mã đặc biệt (không có ranh giới địa lý trên bản đồ NYC):**
    - `264`: `Borough = "Unknown"`, `Zone = "N/A"`, `service_zone = "N/A"`.
    - `265`: `Borough = "N/A"`, `Zone = "Outside of NYC"`, `service_zone = "N/A"`.

---

## 2. Dữ liệu chuyến đi chính: `Yellow Taxi Trip Record Data/`

Chứa dữ liệu giao dịch chuyến đi taxi vàng (Fact data) của NYC Taxi and Limousine Commission (TLC) theo từng tháng ở định dạng **Apache Parquet**, tổng cộng **24 file** với **89.892.322 bản ghi**.

### 2.1. Thư mục `2024/`
- **Dữ liệu:** [`yellow_tripdata_2024-01.parquet`](./Yellow%20Taxi%20Trip%20Record%20Data/2024/yellow_tripdata_2024-01.parquet) đến `yellow_tripdata_2024-12.parquet` (**12 file**, tổng **41.169.720 bản ghi**).
- **Schema:** Gồm **19 cột** (từ `VendorID` đến `Airport_fee`, chưa có cột `cbd_congestion_fee`).
- **Script mẫu [`main.py`](./Yellow%20Taxi%20Trip%20Record%20Data/2024/main.py):** Script Python tối giản (4 dòng) dùng `pandas.read_parquet("yellow_tripdata_2024-01.parquet")` và `print(df.head())` để kiểm tra nhanh 5 dòng đầu của dữ liệu tháng 01/2024.

| File | Số dòng | Row Groups | Dung lượng (bytes) |
| :--- | ---: | ---: | ---: |
| `yellow_tripdata_2024-01.parquet` | 2.964.624 | 3 | 49.961.641 |
| `yellow_tripdata_2024-02.parquet` | 3.007.526 | 3 | 50.349.284 |
| `yellow_tripdata_2024-03.parquet` | 3.582.628 | 4 | 60.078.280 |
| `yellow_tripdata_2024-04.parquet` | 3.514.289 | 4 | 59.133.625 |
| `yellow_tripdata_2024-05.parquet` | 3.723.833 | 4 | 62.553.128 |
| `yellow_tripdata_2024-06.parquet` | 3.539.193 | 4 | 59.859.922 |
| `yellow_tripdata_2024-07.parquet` | 3.076.903 | 3 | 52.299.432 |
| `yellow_tripdata_2024-08.parquet` | 2.979.183 | 3 | 51.067.350 |
| `yellow_tripdata_2024-09.parquet` | 3.633.030 | 4 | 61.170.186 |
| `yellow_tripdata_2024-10.parquet` | 3.833.771 | 4 | 64.346.071 |
| `yellow_tripdata_2024-11.parquet` | 3.646.369 | 4 | 60.658.709 |
| `yellow_tripdata_2024-12.parquet` | 3.668.371 | 4 | 61.524.085 |
| **Tổng năm 2024** | **41.169.720** | — | — |

### 2.2. Thư mục `2025/`
- **Dữ liệu:** [`yellow_tripdata_2025-01.parquet`](./Yellow%20Taxi%20Trip%20Record%20Data/2025/yellow_tripdata_2025-01.parquet) đến `yellow_tripdata_2025-12.parquet` (**12 file**, tổng **48.722.602 bản ghi**).
- **Schema:** Gồm **20 cột** — giữ nguyên 19 cột của năm 2024 và **bổ sung cột `cbd_congestion_fee` (`DOUBLE`)** (phí giảm ùn tắc vùng trung tâm Manhattan CBD của MTA, áp dụng từ `05/01/2025`).

| File | Số dòng | Row Groups | Dung lượng (bytes) |
| :--- | ---: | ---: | ---: |
| `yellow_tripdata_2025-01.parquet` | 3.475.226 | 4 | 59.158.238 |
| `yellow_tripdata_2025-02.parquet` | 3.577.543 | 4 | 60.343.086 |
| `yellow_tripdata_2025-03.parquet` | 4.145.257 | 4 | 69.964.745 |
| `yellow_tripdata_2025-04.parquet` | 3.970.553 | 4 | 67.352.824 |
| `yellow_tripdata_2025-05.parquet` | 4.591.845 | 5 | 77.837.865 |
| `yellow_tripdata_2025-06.parquet` | 4.322.960 | 5 | 73.542.954 |
| `yellow_tripdata_2025-07.parquet` | 3.898.963 | 4 | 66.943.728 |
| `yellow_tripdata_2025-08.parquet` | 3.574.091 | 4 | 62.293.743 |
| `yellow_tripdata_2025-09.parquet` | 4.251.015 | 5 | 72.432.945 |
| `yellow_tripdata_2025-10.parquet` | 4.428.699 | 5 | 75.267.589 |
| `yellow_tripdata_2025-11.parquet` | 4.181.444 | 4 | 71.134.255 |
| `yellow_tripdata_2025-12.parquet` | 4.305.006 | 5 | 73.701.327 |
| **Tổng năm 2025** | **48.722.602** | — | — |

### 2.3. Chi tiết Schema các file Parquet (2024–2025)

| STT | Tên cột (Parquet) | Kiểu Parquet | Ý nghĩa |
| :---: | :--- | :--- | :--- |
| 1 | `VendorID` | `INT32` | Mã nhà cung cấp hệ thống TPEP (`1`=CMT, `2`=Curb Mobility, `6`=Myle, `7`=Helix) |
| 2 | `tpep_pickup_datetime` | `INT64 (TIMESTAMP_MICROS)` | Thời điểm bật đồng hồ tính cước (đón khách) |
| 3 | `tpep_dropoff_datetime` | `INT64 (TIMESTAMP_MICROS)` | Thời điểm tắt đồng hồ tính cước (trả khách) |
| 4 | `passenger_count` | `INT64` | Số lượng hành khách (tài xế nhập thủ công) |
| 5 | `trip_distance` | `DOUBLE` | Quãng đường chuyến đi (dặm) |
| 6 | `RatecodeID` | `INT64` | Mã biểu giá cuối chuyến (`1`=Standard, `2`=JFK, `3`=Newark, `4`=Nassau/Westchester, `5`=Negotiated, `6`=Group ride, `99`=Null/Unknown) |
| 7 | `store_and_fwd_flag` | `BYTE_ARRAY (UTF8)` | Cờ lưu tạm rồi chuyển tiếp khi mất kết nối (`Y` / `N`) |
| 8 | `PULocationID` | `INT32` | Mã phân vùng đón khách (FK -> `LocationID`) |
| 9 | `DOLocationID` | `INT32` | Mã phân vùng trả khách (FK -> `LocationID`) |
| 10 | `payment_type` | `INT64` | Hình thức thanh toán (`0`=Flex Fare, `1`=Credit card, `2`=Cash, `3`=No charge, `4`=Dispute, `5`=Unknown, `6`=Voided trip) |
| 11 | `fare_amount` | `DOUBLE` | Cước cơ bản theo thời gian & quãng đường (USD) |
| 12 | `extra` | `DOUBLE` | Phụ phí phát sinh (giờ cao điểm, qua đêm, USD) |
| 13 | `mta_tax` | `DOUBLE` | Thuế MTA tự động kích hoạt (USD) |
| 14 | `tip_amount` | `DOUBLE` | Tiền tip — chỉ ghi nhận tự động với thẻ tín dụng, không gồm tip tiền mặt (USD) |
| 15 | `tolls_amount` | `DOUBLE` | Tổng phí cầu đường trong chuyến (USD) |
| 16 | `improvement_surcharge` | `DOUBLE` | Phụ phí cải thiện cơ sở hạ tầng từ năm 2015 (USD) |
| 17 | `total_amount` | `DOUBLE` | Tổng tiền thu của khách, không gồm tip tiền mặt (USD) |
| 18 | `congestion_surcharge` | `DOUBLE` | Phụ phí tắc nghẽn bang New York (USD) |
| 19 | `Airport_fee` | `DOUBLE` | Phí sân bay khi đón khách tại LGA hoặc JFK (USD) |
| 20 | `cbd_congestion_fee` | `DOUBLE` | Phí giảm ùn tắc khu vực trung tâm MTA từ 05/01/2025 (**chỉ có từ bộ dữ liệu 2025**) |

---

## 3. Dữ liệu bản đồ không gian: `taxi_zones/`

Đây là **một bộ ESRI Shapefile thống nhất** gồm 5 file thành phần đi kèm để phần mềm GIS/BI (QGIS, GeoPandas, Power BI, Tableau, ...) đọc đầy đủ cả hình học, thuộc tính, hệ tọa độ và bảng mã ký tự. Bộ dữ liệu mô tả ranh giới **263 phân vùng (`LocationID` từ `1` đến `263`, không trùng lặp; thiếu `264` và `265`)**.

| Thành phần | Dung lượng | Ý nghĩa | Mô tả chi tiết |
| :--- | ---: | :--- | :--- |
| [`taxi_zones.shp`](./taxi_zones/taxi_zones.shp) | 1.586.264 bytes | File hình học chính | Lưu tọa độ ranh giới **263 đa giác (`Polygon`, shape_type = 5)**; bounding box chiếu: `(913175.11, 120121.88, 1067382.51, 272844.29)`. |
| [`taxi_zones.dbf`](./taxi_zones/taxi_zones.dbf) | 59.927 bytes | Bảng thuộc tính (dBASE) | Lưu dữ liệu bảng gắn với 263 polygon, gồm 6 cột: `OBJECTID` (N9), `Shape_Leng` (N24.15), `Shape_Area` (N24.15), `zone` (C80), `LocationID` (N9), `borough` (C80). |
| [`taxi_zones.shx`](./taxi_zones/taxi_zones.shx) | 2.204 bytes | File chỉ mục hình học | Lưu chỉ mục vị trí/offset cho **263 đối tượng** để truy xuất nhanh từng polygon trong `.shp`. |
| [`taxi_zones.prj`](./taxi_zones/taxi_zones.prj) | 565 bytes | Định nghĩa hệ quy chiếu | Khai báo hệ tọa độ chiếu `NAD_1983_StatePlane_New_York_Long_Island_FIPS_3104_Feet` (datum `D_North_American_1983`, đơn vị `US survey foot`). |
| [`taxi_zones.cpg`](./taxi_zones/taxi_zones.cpg) | 5 bytes | Khai báo bảng mã ký tự | Nội dung là `UTF-8`, chỉ định encoding khi đọc chuỗi văn bản trong `.dbf`. |

---

## 4. Dữ liệu mẫu dạng Excel: `example_dataset/`

Thư mục này chứa các bản trích xuất hoặc phiên bản thu gọn dưới dạng `.xlsx` giúp mở kiểm tra nhanh bằng Excel hoặc thử nghiệm luồng đọc dữ liệu:

| Thành phần | Dung lượng | Sheet | Số dòng dữ liệu | Ý nghĩa & Mô tả |
| :--- | ---: | :--- | ---: | :--- |
| [`yellow_tripdata_2024_01_5000.xlsx`](./example_dataset/yellow_tripdata_2024_01_5000.xlsx) | 499.533 bytes | `Sheet1` | 5.000 (+1 header) | Trích mẫu **5.000 chuyến đi** từ dữ liệu tháng 01/2024 (đủ 19 cột chuẩn năm 2024 từ `VendorID` đến `Airport_fee`). |
| [`taxi+_zone_lookup.xlsx`](./example_dataset/taxi+_zone_lookup.xlsx) | 18.610 bytes | `taxi+_zone_lookup` | 265 (+1 header) | Bản Excel của `taxi+_zone_lookup.csv` (4 cột: `LocationID`, `Borough`, `Zone`, `service_zone`, gồm cả `264` và `265`). |
| [`taxi_zones.xlsx`](./example_dataset/taxi_zones.xlsx) | 24.921 bytes | `Sheet1` | 263 (+1 header) | Bản Excel trích xuất phần bảng thuộc tính từ `taxi_zones.dbf` (6 cột: `OBJECTID`, `Shape_Leng`, `Shape_Area`, `zone`, `LocationID`, `borough`). |

---

## 5. Tài liệu giải thích & đặc tả cấu trúc: `explanation/`

| Thành phần | Dung lượng | Ý nghĩa & Mô tả chi tiết |
| :--- | ---: | :--- |
| [`data_dictionary_trip_records_yellow.pdf`](./explanation/data_dictionary_trip_records_yellow.pdf) | 148.556 bytes | **Từ điển dữ liệu chính thức (tiếng Anh)** của NYC TLC (cập nhật `18/03/2025`, 1 trang), giải thích định nghĩa và bảng mã cho toàn bộ 20 trường dữ liệu Yellow Taxi. |
| [`trip_records_yellow_vi.md`](./explanation/trip_records_yellow_vi.md) | 8.923 bytes | **Bản dịch & mở rộng tiếng Việt** của Data Dictionary, gồm: (1) giải thích thuật ngữ `TPEP`, `MTA`, `TLC`, `CBD`; (2) bảng mô tả 20 trường dữ liệu; (3) 3 lưu ý thiết kế ETL/Data Warehouse (công thức `total_amount`, xử lý `tip_amount` theo thẻ tín dụng, tính `trip_duration` & `trip_speed` và lọc dữ liệu bất thường). |
| [`Cấu trúc dataset.pdf`](./explanation/C%E1%BA%A5u%20tr%C3%BAc%20dataset.pdf) | 158.164 bytes | **Tài liệu phân tích cấu trúc thuộc tính theo mô hình BI/OLAP** (4 trang), mô tả cả 3 nguồn dữ liệu (`Yellow Taxi Trip Records 2024–2025`, `taxi_zone_lookup.csv`, `taxi_zones.shp`) theo các chiều phân loại: `Type` (`C`/`Q`/`Spatial`), `Key/Value`, `Direction` (`Sequential`), `Hierarchical` (`Năm > Quý > Tháng > Ngày > Giờ`, `Zone > Borough`), `Continuous/Discrete` và `Semantic`. |

---

## 6. Mối liên kết & lưu ý kỹ thuật quan trọng khi làm ETL

1. **Liên kết khóa ngoại (Fact – Dimension):**
   - `PULocationID` và `DOLocationID` trong các file `.parquet` nối với `LocationID` trong `taxi+_zone_lookup.csv` (`265` ID) và `taxi_zones.shp/.dbf` (`263` ID).
   - Khi vẽ bản đồ bằng shapefile (`263` polygon), các bản ghi có `LocationID = 264` (`Unknown`) hoặc `265` (`Outside of NYC`) sẽ không khớp được với polygon nào — cần `LEFT JOIN` hoặc xử lý riêng để không làm mất doanh thu/số chuyến khi tổng hợp.
2. **Đồng bộ schema giữa năm 2024 và 2025:**
   - Bộ 2024 chỉ có **19 cột**, bộ 2025 có **20 cột** (thêm `cbd_congestion_fee`). Khi nạp chung vào Staging/Warehouse, cần chuẩn hóa schema (ví dụ thêm cột `cbd_congestion_fee = 0.0` hoặc `NULL` cho các file năm 2024).
3. **Chú ý chữ hoa/thường tên cột `Airport_fee`:**
   - Trong dữ liệu thực tế (tất cả 24 file `.parquet`, `yellow_tripdata_2024_01_5000.xlsx`) và `Cấu trúc dataset.pdf`, tên cột là `Airport_fee` (chữ `A` viết hoa), khác với chữ thường `airport_fee` trong `data_dictionary_trip_records_yellow.pdf` và `trip_records_yellow_vi.md`.
4. **Tính nhất quán của `Shape_Leng` và `Shape_Area`:**
   - Hệ tọa độ trong `taxi_zones.prj` dùng đơn vị `US survey foot`, nhưng giá trị `Shape_Leng` và `Shape_Area` trong `taxi_zones.dbf` rất nhỏ (dạng thập phân bậc `0.00078`–`0.43`, không khớp đơn vị feet). Nếu cần tính diện tích hoặc chu vi chính xác, nên tính lại trực tiếp từ hình học `.shp` thay vì dùng hai cột sẵn có này.
5. **Phân tích tiền tip (`tip_amount`):**
   - Chỉ phản ánh tiền tip thanh toán qua thẻ tín dụng (`payment_type = 1`); các chuyến tiền mặt (`payment_type = 2`) thường có `tip_amount = 0`.
