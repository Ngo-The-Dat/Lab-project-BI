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
