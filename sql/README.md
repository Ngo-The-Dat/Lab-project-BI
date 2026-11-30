# Script tạo CSDL

| File DuckDB | Schema | Script (chạy theo thứ tự) |
| :--- | :--- | :--- |
| `warehouse/taxi_stage.duckdb` | `etl` (metadata), `stage` | `init_metadata.sql` → `extend_metadata.sql` → `create_stage.sql` |
| `warehouse/taxi_dds.duckdb` | `main` (Star Schema) | `create_dds.sql` → `seed_dds_dimensions.sql` |
| `warehouse/metadata_demo.duckdb` | `etl` | Chỉ dùng cho pipeline `metadata_demo` (ảnh minh họa báo cáo) |

Mọi script đều chạy lại được nhiều lần (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`).

**Cách chạy:** dùng pipeline Mage `init_warehouse`. Block `init_warehouse` tạo 2 file. Block `test_warehouse` kiểm thử các script trên thư mục tạm.

## Vì sao metadata nằm chung file với Stage

- **Nạp file phải nguyên tử.** Nạp một file Parquet vào `stage.stg_yellow_taxi_trips` và ghi `etl.loaded_files` phải cùng COMMIT hoặc cùng ROLLBACK. Nhưng DuckDB chỉ cho **một giao dịch ghi vào một database**, nên `etl` phải ở cùng file với `stage`. Ca 8 trong `test_warehouse` chứng minh giới hạn này.
- **Stage là vùng làm việc của ETL.** DDS chỉ chứa Star Schema sạch để xuất sang Power BI.
- **Ít file hơn thì ít lock hơn.** Mỗi file DuckDB chỉ có một tiến trình được ghi tại một thời điểm.

## Nạp stage → DDS

Có hai luồng: `stage_to_dds_dim` nạp lại toàn bộ `Dim_Location` (SCD1), còn `stage_to_dds_fact` nạp Fact theo từng file mới hoặc vừa đổi trong stage (LSET/CET của nguồn `stage`). Chi tiết ở `implementation-plan.md`.

Chuỗi xử lý cho mỗi file khi nạp Fact:

1. Mở `taxi_stage.duckdb`, rồi `ATTACH 'taxi_dds.duckdb' AS dds`.
2. Trong một giao dịch chỉ ghi DDS: `DELETE FROM dds.Fact_TaxiTrip WHERE Source_File = ?`, rồi `INSERT ... SELECT` từ stage.
3. COMMIT, sau đó ghi `etl.event_log` trong một giao dịch riêng ở file stage.

Nếu lỗi xảy ra giữa bước 2 và 3, chạy lại sẽ xóa rồi nạp lại đúng file đó, nên không bị trùng dữ liệu. Đây là lý do có cột `Source_File` trên Fact.

## Ghi chú cho Power BI

- `Dim_Date` có dòng `-1` với `Full_Date = NULL`. Hãy lọc dòng này trong Power Query trước khi *Mark as date table*.
- `Time_Of_Day_Sort` dùng cho *Sort by column* của `Time_Of_Day_Bucket`.
- Không xuất cột `Fact_TaxiTrip.Source_File`.
