# Dashboard Power BI: NYC Yellow Taxi 2024–2025

Thư mục này chứa toàn bộ phần Report / OLAP / Dashboard của đồ án. Thiết kế chi tiết và cơ sở lý thuyết nằm ở [THIET_KE_DASHBOARD.md](THIET_KE_DASHBOARD.md).

## Thành phần

| Đường dẫn | Vai trò |
|---|---|
| `NYC_Yellow_Taxi_Dashboard.pbix` | File nộp; mở bằng Power BI Desktop, đã có sẵn dữ liệu. Không commit (xem Lưu ý) |
| `NYC_Yellow_Taxi_Dashboard.pbip` + `.SemanticModel/` + `.Report/` | Cùng dashboard ở dạng Power BI Project (TMDL + PBIR), đọc và diff được bằng git |
| `olap/rebuild_dds.py` | Dựng lại DDS từ dataset bằng SQL của pipeline `etl_taxi`, xuất `warehouse/dds_local/` |
| `olap/build_olap.py` | Tính các cuboid tổng hợp từ DDS, xuất `warehouse/olap/` |
| `tools/gen_model.py` | Sinh semantic model (bảng, quan hệ, hierarchy, measure DAX) |
| `tools/gen_report.py` | Sinh report (trang, visual, bookmark, theme, bản đồ) |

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
3. **Sinh model và report** (`.SemanticModel/` và `.Report/` trong repo đã là output của hai lệnh này; chạy lại khi sửa script):

   ```
   python dashboard/tools/gen_model.py --data-folder warehouse/olap
   python dashboard/tools/gen_report.py
   ```

   Trên Windows, nếu terminal báo lỗi mã hóa khi in tiếng Việt thì đặt `PYTHONIOENCODING=utf-8` trước khi chạy.
4. **Mở và refresh:**
   - Mở `NYC_Yellow_Taxi_Dashboard.pbip` bằng Power BI Desktop.
   - Nếu repo nằm ở thư mục khác máy làm báo cáo: vào Transform data → Edit parameters, sửa `DataFolder` thành đường dẫn tuyệt đối tới `warehouse\olap\`, có dấu `\` ở cuối.
   - Bấm Refresh. Nạp khoảng 14 triệu dòng tổng hợp, mất vài phút.
   - Kiểm tra nhanh: thẻ Số chuyến ở trang Tổng quan (không lọc) phải là 89,89M (89.892.258).
5. **Xuất file nộp:** File → Save as → chọn kiểu *Power BI file (\*.pbix)* → lưu thành `dashboard/NYC_Yellow_Taxi_Dashboard.pbix`.

## Sửa dashboard
- Nguồn của dashboard là hai script `tools/gen_model.py` (bảng, quan hệ, measure, field parameter, bước Power Query) và `tools/gen_report.py` (trang, visual, vị trí, định dạng). Sửa ở đây rồi chạy lại bước 3–5.
- Mỗi lần chạy, `gen_model.py` xóa và ghi lại `.SemanticModel/definition/`, còn `gen_report.py` ghi lại `.Report/`. Mọi chỉnh tay trong Power BI Desktop mà chưa đưa vào script sẽ mất.
- Nếu đã chỉnh tay trong Desktop: lưu file, rồi so phần report trong file đã lưu với `.Report/` (file `.pbix` là ZIP, phần report nằm ở `Report/definition/`; bản `.pbip` thì diff thẳng bằng git). Đưa từng khác biệt vào script trước khi sinh lại. Thay đổi trong model (measure, bảng mới) xem trong Desktop ở TMDL view.
- Script giữ tên visual cố định (băm từ khóa trang + khóa visual), nên diff giữa các lần sinh chỉ chứa phần thật sự đổi.

## Dùng dashboard
- Thanh nút ở góc phải trên dùng để chuyển giữa 7 trang chính. Nút "Xóa bộ lọc" đưa mọi slicer về mặc định.
- **Drill:** các biểu đồ có hierarchy có mũi tên ở góc trên. Bật mũi tên xuống rồi bấm vào một phần tử để đi xuống một mức; mũi tên lên để quay lại.
- **Drill-through:** chuột phải vào một zone (thanh doanh thu ở trang Tổng quan sau khi drill xuống zone, hoặc bản đồ) → Drill through → Chi tiết zone. Chuột phải vào một ngày ở biểu đồ đường trang Tổng quan (mức Ngày) → Chi tiết ngày. Nút "← Quay lại" trở về trang trước.
- **Trang Nhân tố DT:** chọn Kỳ gốc và Kỳ so sánh; ba nút phía trên khung trái đổi giữa cầu theo hiệu ứng, cầu theo khoản phí và cây phân rã. Trong Power BI Desktop cần giữ Ctrl khi bấm nút; ở Power BI Service hoặc chế độ Reading view thì bấm thường.
- **Trang Thời gian:** ô "Đón / Trả" ở góc phải đổi heatmap giữa lượt đón và lượt trả bình quân mỗi ngày.
- **Ma trận có hierarchy** (Thanh toán: quận × hình thức thanh toán; Khu vực: doanh thu quận × hãng): bấm dấu + ở một quận để mở các zone của quận đó.
- **Trang Khu vực và Bản đồ:** ô "Phân tích theo" và "Chỉ số" đổi chiều hoặc chỉ số của bảng và biểu đồ đường.

## Lưu ý
- File `.pbix` nặng khoảng 183 MB, vượt giới hạn 100 MB mỗi file của GitHub. Nộp file này qua Moodle hoặc Drive; muốn đưa lên GitHub thì phải dùng Git LFS. Cả `*.pbix` và cache `.pbi/cache.abf` của bản PBIP đều nằm trong `dashboard/.gitignore`.
- Report có bộ lọc cấp report Năm ∈ {2024, 2025}, để loại 774 lượt trả rơi vào ngày 01/01/2026.
- Một số tổ hợp không có cuboid phù hợp, ví dụ lượt trả theo hãng hoặc Top tuyến theo giờ. Visual sẽ để trống thay vì hiển thị số sai. Chi tiết ở mục 2.3 và 7 của tài liệu thiết kế.
- Định dạng số theo cài đặt vùng của Windows. Các dòng chữ sinh bằng DAX (câu kết luận ở trang Nhân tố DT, dòng ▲▼ dưới thẻ KPI) dùng culture en-US của model, nên dấu thập phân có thể khác với số trên thẻ.
- Nhãn dải quãng đường "0 dặm (Không hợp lệ)" của ETL được model rút gọn thành "0 dặm" bằng một bước Replace Values trong Power Query của `Dim_TripProfile`; dữ liệu Parquet và SQL của nhóm không đổi.
- Biểu đồ "Doanh thu mỗi chuyến thay đổi ở khoản phí nào?" (trang Nhân tố DT) tính trên chuyến hợp lệ, giống thẻ Doanh thu mỗi chuyến. Dòng "Chênh lệch khác" là phần `total_amount` không khớp tổng các khoản phí (Flex Fare, Vendor 1), nên các dòng cộng lại đúng bằng Δ doanh thu mỗi chuyến.
