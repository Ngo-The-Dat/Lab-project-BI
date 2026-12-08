# Dashboard Power BI: NYC Yellow Taxi 2024–2025

Thư mục này chứa toàn bộ phần Report / OLAP / Dashboard của đồ án. Thiết kế chi tiết và cơ sở lý thuyết nằm ở [THIET_KE_DASHBOARD.md](THIET_KE_DASHBOARD.md).

## Thành phần

| Đường dẫn | Vai trò |
|---|---|
| `NYC_Yellow_Taxi_Dashboard.pbix` | File nộp; mở bằng Power BI Desktop, đã có sẵn dữ liệu. Không commit, tải ở mục **Releases** của repo (xem Lưu ý) |
| `NYC_Yellow_Taxi_Dashboard.pbip` + `.SemanticModel/` + `.Report/` | Bản gốc của dashboard, dạng Power BI Project (TMDL + PBIR), đọc và diff được bằng git. Không chứa dữ liệu |
| `olap/rebuild_dds.py` | Dựng lại DDS từ dataset bằng SQL của pipeline `etl_taxi`, xuất `warehouse/dds_local/` |
| `olap/build_olap.py` | Tính các cuboid tổng hợp từ DDS, xuất `warehouse/olap/` |

`warehouse/` nằm trong `.gitignore`, nên Parquet và cache dữ liệu không được commit. Muốn có lại dữ liệu thì chạy bước 1–2 bên dưới.

## Yêu cầu
- Python 3.11 với `duckdb` 1.5.x. Bước 1 cần extension `spatial`; DuckDB tự tải ở lần chạy đầu.
- Power BI Desktop 2.158 (bản dùng khi làm dashboard) hoặc mới hơn. Bản cũ hơn có thể không mở được report lưu ở định dạng PBIR.
- Thư mục `dataset/` của repo đủ 24 file Parquet, `taxi+_zone_lookup.csv` và `taxi_zones/`.
- RAM trống khoảng 4 GB khi chạy bước 1 và khi refresh trong Power BI.

## Chạy lại từ đầu
Chạy các lệnh ở thư mục gốc của repo.

1. **Dựng DDS:**

   ```
   python dashboard/olap/rebuild_dds.py
   ```

   - Trên máy làm báo cáo, mỗi file tháng mất khoảng 13 giây; cả lượt chạy khoảng 10 phút.
   - Cuối lượt chạy, script đối soát với số liệu chính thức của nhóm: Fact 89.892.258 dòng, outlier 3.056.557, Dim_Location 266, không có khóa -1. Có dòng FAIL thì dừng ở đây.
   - Nếu đã có `warehouse/dds_export/` từ pipeline `validate_export` của nhóm thì bỏ qua bước này.
2. **Tính tầng OLAP:**

   ```
   python dashboard/olap/build_olap.py --dds warehouse/dds_local --out warehouse/olap
   ```

   - Dùng `--dds warehouse/dds_export` nếu lấy DDS của nhóm.
   - Chạy khoảng 1–2 phút. Kết quả gồm 4 cuboid, 8 bảng Dim, `taxi_zones.topojson` và `_dap_an.json` (số liệu đối chiếu).
3. **Mở và refresh:**
   - Mở `NYC_Yellow_Taxi_Dashboard.pbip` bằng Power BI Desktop.
   - Nếu repo nằm ở thư mục khác máy làm báo cáo: vào Transform data → Edit parameters, sửa `DataFolder` thành đường dẫn tuyệt đối tới `warehouse\olap\`, có dấu `\` ở cuối.
   - Bấm Refresh. Nạp khoảng 14 triệu dòng tổng hợp, mất vài phút.
   - Kiểm tra nhanh: thẻ Trip Count ở trang Overview (không lọc) phải là 89,89M (89.892.258).
4. **Xuất file nộp:** File → Save as → chọn kiểu *Power BI file (\*.pbix)* → lưu thành `dashboard/NYC_Yellow_Taxi_Dashboard.pbix`.

## Sửa dashboard
- Bản gốc là thư mục PBIP. Mở `NYC_Yellow_Taxi_Dashboard.pbip` bằng Power BI Desktop, sửa, rồi Ctrl+S: Desktop ghi thẳng vào `.SemanticModel/` và `.Report/`, sau đó commit hai thư mục này.
- Không sửa trên file `.pbix`, vì thay đổi ở đó không về lại PBIP. Nếu lỡ sửa trên `.pbix`: mở file đó, File → Save as → *Power BI project files (\*.pbip)*, ghi đè `NYC_Yellow_Taxi_Dashboard.pbip`.
- Sửa xong thì xuất lại `.pbix` (bước 4) và thay file đính kèm ở Releases.
- Bản đầu của model và report được sinh bằng script `tools/gen_model.py`, `tools/gen_report.py` (commit `b1b0cde`). Từ đợt chuyển sang tiếng Anh, dashboard được sửa trực tiếp trong Desktop nên hai script đã bỏ khỏi repo; xem lại trong lịch sử git nếu cần.

## Dùng dashboard
- Thanh nút ở góc phải trên dùng để chuyển giữa 7 trang chính. Nút "Clear filters" đưa mọi slicer về mặc định.
- **Drill:** các biểu đồ có hierarchy có mũi tên ở góc trên. Bật mũi tên xuống rồi bấm vào một phần tử để đi xuống một mức; mũi tên lên để quay lại.
- **Drill-through:** chuột phải vào một zone (thanh doanh thu ở trang Overview sau khi drill xuống zone, hoặc bản đồ) → Drill through → Zone Detail. Chuột phải vào một ngày ở biểu đồ đường trang Overview (mức Full_Date) → Day Detail. Nút "← Back" trở về trang trước.
- **Trang Drivers:** chọn Base_Period và Compare_Period; ba nút phía trên khung trái đổi giữa cầu theo hiệu ứng, cầu theo khoản phí và cây phân rã. Trong Power BI Desktop cần giữ Ctrl khi bấm nút; ở Power BI Service hoặc chế độ Reading view thì bấm thường.
- **Trang Time:** ô "Pickup or Dropoff" ở góc phải đổi heatmap giữa lượt đón và lượt trả bình quân mỗi ngày.
- **Ma trận có hierarchy** (Payment: quận × hình thức thanh toán; Area: doanh thu quận × hãng): bấm dấu + ở một quận để mở các zone của quận đó.
- **Trang Area và Map:** ô "Analyze By" và "Metric" đổi chiều hoặc chỉ số của bảng và biểu đồ đường.

## Lưu ý
- File `.pbix` nặng khoảng 183 MB vì chứa dữ liệu đã nạp (4 cuboid, khoảng 14 triệu dòng), vượt giới hạn 100 MB mỗi file của GitHub. File được đính kèm ở mục **Releases** của repo (giới hạn 2 GB mỗi file), hoặc nộp qua Moodle/Drive. Cả `*.pbix` và cache `.pbi/cache.abf` của bản PBIP đều nằm trong `dashboard/.gitignore`.
- Report có bộ lọc cấp report Năm ∈ {2024, 2025}, để loại 774 lượt trả rơi vào ngày 01/01/2026.
- Một số tổ hợp không có cuboid phù hợp, ví dụ lượt trả theo hãng hoặc Top tuyến theo giờ. Visual sẽ để trống thay vì hiển thị số sai. Chi tiết ở mục 2.3 và 7 của tài liệu thiết kế.
- Định dạng số theo cài đặt vùng của Windows. Các dòng chữ sinh bằng DAX (câu kết luận ở trang Drivers, dòng ▲▼ dưới thẻ KPI) dùng culture en-US của model, nên dấu thập phân có thể khác với số trên thẻ.
- Dashboard dùng tiếng Anh, tên cột theo DDS (report mục 4.2). Bốn cột DDS có nhãn tiếng Việt (`RateCode_Name`, `Payment_Type_Name`, `Passenger_Group`, `Distance_Band`) được `build_olap.py` dịch sang tiếng Anh theo mã (`RatecodeID`, `payment_type`, `Passenger_Group_Code`, `Distance_Band_Code`); "0 dặm (Không hợp lệ)" hiển thị là "0 mi". DDS và SQL của nhóm không đổi.
- Biểu đồ "Which fees changed revenue per trip?" (trang Drivers) tính trên chuyến hợp lệ, giống thẻ Revenue per Trip. Dòng "Other difference" là phần `total_amount` không khớp tổng các khoản phí (Flex Fare, Vendor 1), nên các dòng cộng lại đúng bằng Δ doanh thu mỗi chuyến.
