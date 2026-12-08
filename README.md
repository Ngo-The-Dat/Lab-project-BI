# Lab-project-BI — ETL NYC Yellow Taxi 2024–2025

ETL cho đồ án BI (CSC12107, nhóm 11). Dữ liệu gồm 24 file Parquet, khoảng 90 triệu chuyến. Luồng xử lý đi từ Parquet vào Stage, rồi vào DDS (Star Schema). Công cụ: Docker, Mage AI, DuckDB.
Thiết kế chi tiết xem [implementation-plan.md](implementation-plan.md).

## Thư mục

| Đường dẫn | Nội dung |
| :--- | :--- |
| `dataset/` | Dữ liệu nguồn: 24 Parquet, taxi zone lookup, shapefile ranh giới (~1,5 GB) |
| `sql/` | Script tạo metadata (`etl`), Stage, DDS và seed các Dim |
| `lab_project_bi/` | Project Mage: block trong `custom/`, hàm dùng chung trong `utils/etl.py` |
| `warehouse/` | Sinh ra khi chạy: `taxi_stage.duckdb` (metadata + Stage), `taxi_dds.duckdb` (DDS), `dds_export/` (bàn giao) |
| `dashboard/` | Dashboard Power BI (dạng PBIP), script dựng tầng OLAP và script sinh model/report. Xem [dashboard/README.md](dashboard/README.md) |

## Pipeline

| Pipeline | Việc |
| :--- | :--- |
| `etl_taxi` | Nạp dữ liệu: `prepare → lookup_to_stage → boundary_to_stage → trip_to_stage → stage_to_dds_dim → stage_to_dds_fact → finalize` |
| `validate_export` | Đối soát Parquet ↔ Stage ↔ Fact (`validate_etl`), nếu PASS thì xuất DDS ra `warehouse/dds_export/` (`export_dds`) |
| `init_warehouse` | Chỉ tạo 2 file DB rỗng và kiểm tra. Không bắt buộc, vì `prepare` tự làm việc này |

## Yêu cầu

- Docker với Docker Compose.
- RAM: ETL giữ PK + 10 FK trên Fact, nên DuckDB cần nhiều bộ nhớ.
  - `ETL_MEMORY_LIMIT` (mặc định `4GB`) là giới hạn RAM của DuckDB.
  - Máy cần trống thêm khoảng 3 GB ngoài mức này.
  - Với 2GB, DuckDB đã hết bộ nhớ ở khoảng 46 triệu dòng Fact; 4GB chưa được thử với đủ 90 triệu dòng. Nếu máy có ≥ 16 GB RAM trống, nên đặt khoảng 8GB trở lên.
  - Nếu dùng Docker Desktop: RAM cấp cho Docker (*Settings → Resources*) phải lớn hơn `ETL_MEMORY_LIMIT`.
- Ổ đĩa trống ≥ 40 GB: DDS có PK + FK khoảng 17–25 GB, cộng thêm Stage và file tạm.

## Chạy lượt chính thức

Các lệnh chạy trong thư mục repo.

**1. Khởi động container** (đặt giới hạn RAM theo máy):

```bash
ETL_MEMORY_LIMIT=8GB docker compose up -d --build
```

Mage ở http://localhost:6789. Muốn đổi `ETL_MEMORY_LIMIT` thì chạy lại lệnh trên: `docker compose restart` không nhận giá trị mới.

**2. Xóa DB cũ** nếu có, để `event_log` sạch.

Xóa cả file `.wal`, vì WAL cũ có thể bị áp vào DB mới. File do container tạo (chủ là root), nên xóa từ trong container:

```bash
docker exec mage_ai_app bash -c 'rm -f /home/src/warehouse/*.duckdb /home/src/warehouse/*.duckdb.wal && rm -rf /home/src/warehouse/tmp /home/src/warehouse/dds_export'
```

**3. Chạy `etl_taxi` lần 1** để nạp toàn bộ:

```bash
docker exec mage_ai_app bash -c 'cd /home/src && mage run lab_project_bi etl_taxi'
```

**4. Chạy `etl_taxi` lần 2** để kiểm tra idempotent: output của block `finalize` (xem trong giao diện Mage) phải cho thấy không luồng nào nạp file nào.

```bash
docker exec mage_ai_app bash -c 'cd /home/src && mage run lab_project_bi etl_taxi'
```

**5. Đối soát và xuất DDS:**

```bash
docker exec mage_ai_app bash -c 'cd /home/src && mage run lab_project_bi validate_export'
```

Mọi dòng của `validate_etl` phải là PASS (dòng INFO chỉ để tham khảo). Có FAIL thì pipeline báo lỗi và không xuất.
Bàn giao cho nhóm dashboard thư mục `warehouse/dds_export/`, gồm:
- 8 file Parquet;
- `taxi_zones.topojson`;
- `README.md` ghi số dòng và lưu ý khi dùng.

Có thể chạy các bước 3–5 từ giao diện Mage (*Triggers → Run@once*) thay cho dòng lệnh.

## Lưu ý

- **Chạy cả pipeline**, đừng chạy lẻ từng block trong editor: block lẻ dùng lại `run_id` của lần trước.
- **Không chạy hai pipeline cùng lúc**, và không mở file `.duckdb` bằng công cụ khác khi pipeline đang chạy. DuckDB chỉ cho một tiến trình ghi.
- **Khi lỗi giữa chừng** (kể cả hết bộ nhớ): sửa nguyên nhân rồi chạy lại `etl_taxi`.
  - Stage tự bỏ qua các file đã nạp.
  - Fact nạp lại mọi file của lượt bị dở, kể cả file đã xong, nên có thể lâu. Mỗi file được xóa theo `Source_File` trước khi nạp, nên không bị trùng.
  - Hết bộ nhớ thì tăng `ETL_MEMORY_LIMIT` (bước 1).
- **Xem log từng luồng** ở bảng `etl.event_log` trong `taxi_stage.duckdb`, lọc theo `run_id` mà `finalize` hiển thị.

## Chạy full pipeline: hướng dẫn, cấu hình cần có, bàn giao

Mục này tổng hợp từ lượt chạy chính thức ngày 03/12/2026. Số liệu chi tiết xem mục 12 của [implementation-plan.md](implementation-plan.md).

### Hướng dẫn chạy

Các bước giống mục *Chạy lượt chính thức* ở trên. Trên Windows chạy bằng **PowerShell** như sau:

| Bước | Lệnh |
| :--- | :--- |
| 1. Khởi động container | `$env:ETL_MEMORY_LIMIT='8GB'; docker compose up -d --build` |
| 2. Xóa DB cũ (nếu có) | Lệnh `docker exec ... rm -f ...` ở bước 2 phía trên, dùng nguyên văn |
| 3. Nạp lần 1, chạy nền | `docker exec -d mage_ai_app bash -c 'cd /home/src && mage run lab_project_bi etl_taxi > warehouse/etl_run1.log 2>&1; echo EXIT_CODE=$? >> warehouse/etl_run1.log'` |
| 4. Chạy lần 2 (kiểm tra idempotent) | Như bước 3, ghi log vào `etl_run2.log` |
| 5. Đối soát và xuất | Như bước 3, thay `etl_taxi` bằng `validate_export` và ghi log vào `validate_run.log` |

Lưu ý khi chạy:
- **Chạy nền bằng `docker exec -d`.** Lệnh ở bước 3 ghi log ra file trong `warehouse/`, nên đóng cửa sổ terminal không làm dừng pipeline. Chạy xong, cuối log có `Pipeline run completed.` và `EXIT_CODE=0`.
- **Log của `mage run` chỉ in kết quả khi xong.** Muốn biết pipeline còn chạy, xem kích thước `warehouse/taxi_dds.duckdb` (tăng dần tới khoảng 21 GB) hoặc chạy `docker stats mage_ai_app`.
- **Đặt giới hạn RAM:** cú pháp `ETL_MEMORY_LIMIT=8GB docker compose ...` chỉ chạy được trong bash. PowerShell phải dùng `$env:` như bảng trên.
- **Gọi từ Git Bash:** đường dẫn `/home/src` sau `-w` bị đổi thành đường dẫn Windows. Thêm `MSYS_NO_PATHCONV=1` trước lệnh, hoặc dùng `bash -c 'cd /home/src && ...'`.
- **Chạy bằng giao diện:** có thể chạy từ http://localhost:6789 (*Triggers → Run@once*) thay cho dòng lệnh.

### Cấu hình cần có (đo ở lượt chạy chính thức)

| Hạng mục | Đã dùng khi chạy | Tối thiểu khuyến nghị |
| :--- | :--- | :--- |
| Máy | Windows 11, i5-12400F (6 nhân / 12 luồng), 32 GB RAM | — |
| RAM cấp cho Docker | 15,5 GB (Docker Desktop/WSL2 mặc định lấy ½ RAM máy) | Lớn hơn `ETL_MEMORY_LIMIT` ít nhất 3 GB |
| `ETL_MEMORY_LIMIT` | 8GB; tiến trình ETL dùng tối đa khoảng 6,6 GB | 8GB. 4GB chưa được thử trọn 90 triệu dòng. 2GB thì chắc chắn hết bộ nhớ |
| CPU | 12 luồng; nạp stage dùng khoảng 3,7 nhân, nạp Fact khoảng 1,5 nhân | 4 luồng trở lên |
| Ổ đĩa | `taxi_dds.duckdb` 21,1 GB, `taxi_stage.duckdb` 3,3 GB, bàn giao 1,06 GB, image Docker 5,9 GB (ổ C:) | Trống ≥ 40 GB ở ổ chứa repo, ≥ 10 GB ở ổ của Docker |
| Thời gian | `etl_taxi` lần 1: 82 phút (Fact 81 phút, stage 1 phút); lần 2: khoảng 10 s; `validate_export`: khoảng 1,5 phút; build image lần đầu: khoảng 6 phút | Dành ra khoảng 2 giờ |

Thời gian nạp Fact tăng dần theo kích thước Fact (PK + 10 FK, mỗi FK một chỉ mục), nên các file cuối chậm nhất. Máy có ổ đĩa hoặc CPU chậm hơn sẽ chạy lâu hơn 82 phút.

### Sự cố thường gặp khi thiếu hoặc vừa chạm cấu hình

| Dấu hiệu | Nguyên nhân | Cách xử lý |
| :--- | :--- | :--- |
| `Out of Memory Error` của DuckDB; block `stage_to_dds_fact` báo lỗi | `ETL_MEMORY_LIMIT` quá nhỏ so với chỉ mục PK + 10 FK. Với 2GB đã gặp ở khoảng 46 triệu dòng Fact | Tăng `ETL_MEMORY_LIMIT` (bước 1, phải `up -d` lại; `restart` không nhận giá trị mới), rồi chạy lại `etl_taxi` |
| Container bị kill (exit 137), máy treo hoặc ứng dụng khác bị tắt; `finalize` báo luồng **dừng giữa chừng** | `ETL_MEMORY_LIMIT` gần bằng hoặc lớn hơn RAM của Docker hoặc RAM còn trống của máy | Giữ `ETL_MEMORY_LIMIT` thấp hơn RAM của Docker ít nhất 3 GB. Đóng bớt ứng dụng. Nếu cần, tăng RAM cho Docker (*Settings → Resources*, hoặc `.wslconfig`) |
| Chạy rất chậm, `warehouse/tmp/` phình to | Vừa chạm giới hạn RAM: DuckDB tràn dữ liệu ra đĩa | Tăng `ETL_MEMORY_LIMIT` nếu còn RAM. Nếu không, để chạy tiếp và bảo đảm đủ chỗ trống trên đĩa |
| `IO Error` / `No space left on device` | Hết dung lượng đĩa (DDS 21 GB, cộng file tạm) | Giải phóng ≥ 40 GB, xóa `warehouse/tmp/`, chạy lại `etl_taxi` |
| `Docker Desktop is unable to start`; `wsl --status` báo ảo hóa chưa bật | Ảo hóa chưa bật nên WSL2 không chạy (đã gặp ở máy chạy chính thức) | Bật Intel VT-x / AMD-V trong BIOS, chạy `wsl --install --no-distribution` bằng quyền Administrator, rồi khởi động lại máy |
| `Could not set lock on file` | Có tiến trình khác đang mở file `.duckdb` (pipeline khác, DBeaver, script…) | Đóng tiến trình đó. Không chạy hai pipeline cùng lúc |
| Pipeline đứng yên lâu, kích thước file không tăng | Máy vào chế độ ngủ thì Docker dừng theo | Tắt chế độ ngủ trong lúc chạy. Sau khi máy thức lại, kiểm tra log; nếu lỗi thì chạy lại `etl_taxi` |

Nếu pipeline dừng giữa chừng vì bất kỳ lý do nào, sửa nguyên nhân rồi chạy lại `etl_taxi` (xem mục *Lưu ý*). Không cần xóa DB, trừ khi muốn `event_log` sạch.

### Bàn giao cho người làm Dashboard

**Cách nhận dữ liệu:** dữ liệu bàn giao nằm ở `warehouse/dds_export/`. Thư mục `warehouse/` không được đưa lên Git, nên phải gửi riêng (nén zip, Google Drive, OneDrive…). Thư mục gồm:

| Tệp | Số dòng | Ghi chú |
| :--- | ---: | :--- |
| `Fact_TaxiTrip.parquet` | 89.892.258 | 1,06 GB; mỗi dòng là một chuyến |
| `Dim_Date.parquet` | 1.097 | 2024-01-01 → 2026-12-31, cộng dòng `-1` |
| `Dim_Time.parquet` | 25 | Giờ 0–23, cộng dòng `-1` |
| `Dim_Location.parquet` | 266 | 265 zone, cộng dòng `-1` |
| `Dim_Vendor.parquet` | 5 | |
| `Dim_RateCode.parquet` | 8 | |
| `Dim_PaymentType.parquet` | 8 | |
| `Dim_TripProfile.parquet` | 20 | 4 nhóm khách × 5 dải quãng đường |
| `taxi_zones.topojson` | 263 zone | Dùng cho Shape Map, nối theo `LocationID` |
| `README.md` | — | Quan hệ giữa các bảng và lưu ý chi tiết; **đọc trước khi làm** |

**Các bước trong Power BI:**
1. *Get data → Parquet*, nạp 8 file Parquet ở chế độ **Import**.
2. Tạo quan hệ theo bảng trong `dds_export/README.md`.
   - Date, Time và Location đều có hai vai: đón và trả. Mỗi cặp chỉ để một quan hệ active; quan hệ còn lại để inactive và dùng `USERELATIONSHIP` trong measure.
3. Lọc dòng `-1` của `Dim_Date`, rồi *Mark as date table*.
4. *Sort by column*: sắp `Time_Of_Day_Bucket` theo `Time_Of_Day_Sort`.
5. Bản đồ: Shape Map dùng `taxi_zones.topojson`, nối `LocationID` với `Dim_Location.LocationID`.
6. Đối chiếu số dòng sau khi nạp với bảng trên. Fact phải có đúng 89.892.258 dòng.

**Quy ước dữ liệu cần nhớ khi làm measure:**
- **Cờ chất lượng:** ETL chỉ gắn cờ, không xóa chuyến nào.
  - `is_outlier_trip`: 3.056.557 chuyến. Nên loại khi tính tốc độ, thời lượng, % tip.
  - `is_negative_amount`: 3.587.478 chuyến (hoàn tiền, điều chỉnh).
  - `is_flex_fare`: 15.703.126 chuyến.
- **% tip:** viết measure DAX = tổng `tip_amount` / tổng `fare_amount`. Chỉ tính các chuyến `payment_type = 1` và không phải outlier. Không lấy trung bình tỉ lệ của từng chuyến.
- **Thời lượng:** `trip_duration_sec` tính bằng giây.
- **Chuyến Flex Fare:** `passenger_count`, `congestion_surcharge`, `airport_fee`, `store_and_fwd_flag` để trống (NULL). `RatecodeID` trống được xếp vào mã 99.
- **Phí CBD:** `cbd_congestion_fee` = 0 cho năm 2024.
- **Vendor:** Myle (6) và Helix (7) chiếm khoảng 0,63% số chuyến. Gợi ý gộp thành "Other" trong Power BI.
- **`Zone_Name` không duy nhất:** ví dụ Corona là zone 56 và 57. Luôn nhóm theo `Location_Key` hoặc `LocationID`.

**Có thể gặp với Power BI:**
- **Máy chậm khi nạp Fact:** nạp 90 triệu dòng cần nhiều RAM và mất thời gian refresh. Có thể bỏ những cột không dùng trong Power Query để nhẹ hơn.
- **Publish lên Power BI Service:** file `.pbix` có thể vượt giới hạn dung lượng dataset của gói Pro. Kiểm tra kích thước `.pbix` trước khi publish. Nếu vượt, bỏ bớt cột hoặc tổng hợp trước.
- **Số liệu lệch:** đối chiếu với `validate_etl`. Đối soát của ETL đã PASS, nên lệch thường do bộ lọc trong report hoặc quan hệ inactive.

Có vấn đề về dữ liệu thì báo người phụ trách ETL, kèm tên bảng và điều kiện lọc.

## Dashboard Power BI

Dashboard nằm trong `dashboard/` (dạng PBIP, không chứa dữ liệu). Muốn xem ngay: tải `NYC_Yellow_Taxi_Dashboard.pbix` ở mục **Releases** và mở bằng Power BI Desktop. Hướng dẫn đầy đủ ở [dashboard/README.md](dashboard/README.md), thiết kế ở [dashboard/THIET_KE_DASHBOARD.md](dashboard/THIET_KE_DASHBOARD.md).

Dựng lại dữ liệu từ đầu (chạy ở thư mục gốc repo, cần Python 3.11 + `duckdb`, Power BI Desktop):

```bash
python dashboard/olap/rebuild_dds.py                                          # DDS -> warehouse/dds_local (~10 phút)
python dashboard/olap/build_olap.py --dds warehouse/dds_local --out warehouse/olap   # 4 cuboid (~1-2 phút)
```

Sau đó mở `dashboard/NYC_Yellow_Taxi_Dashboard.pbip` bằng Power BI Desktop, sửa tham số `DataFolder` (Transform data → Edit parameters) thành đường dẫn `warehouse\olap\` trên máy, bấm Refresh, rồi File → Save as → *Power BI file (\*.pbix)* để có file nộp. Nếu đã có `warehouse/dds_export/` từ pipeline `validate_export` thì bỏ bước đầu và dùng `--dds warehouse/dds_export`.

File `.pbix` (~183 MB) không được commit vì vượt giới hạn 100 MB/file của GitHub; bản xuất sẵn nằm ở Releases.
