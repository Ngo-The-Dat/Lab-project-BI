# Thiết kế dashboard Power BI: NYC Yellow Taxi 2024–2025

Tài liệu mô tả tầng OLAP, mô hình ngữ nghĩa và từng trang của dashboard `NYC_Yellow_Taxi_Dashboard.pbix`. Mỗi lựa chọn thiết kế được gắn với yêu cầu của đề, phép OLAP tương ứng và nguồn lý thuyết. Lý thuyết môn học ghi theo số in trên slide: "L5 slide 41" là Lesson 5 bản tiếng Anh, "VN Ch5 slide 28" là Chương 5 bản tiếng Việt. Các khái niệm trực quan hóa không có trong slide được ghi rõ là nguồn ngoài, xem mục 8.

## 1. Phạm vi

| Hạng mục | Giá trị |
|---|---|
| Dữ liệu | Yellow Taxi Trip Records 01/2024–12/2025, Taxi Zone Lookup, Taxi Zone Boundary |
| Số chuyến trong Fact | 89.892.258 |
| Số khách | 97.536.631 |
| Doanh thu (`total_amount`, tính theo nơi đón) | 2.456.933.304,36 USD |
| Số trang | 7 trang chính, 2 trang drill-through, 2 trang tooltip |
| Số visual | 122, trong đó mỗi trang chính có tối đa 8 visual dữ liệu |
| Dung lượng file `.pbix` | khoảng 183 MB |

Yêu cầu của đề được đánh số như sau:
- **Cơ bản:**
  - CB1: số chuyến, số khách theo ngày → tháng → năm.
  - CB2: doanh thu theo quận/zone × hãng tại một thời điểm.
  - CB3: số chuyến theo thanh toán × quận × tháng.
  - CB4: lượt đón/trả theo buổi, thứ, tháng.
  - CB5: số chuyến theo nhóm khách × loại giá × cự ly.
  - CB6: hiệu suất quận, Top N tuyến, tổng doanh thu.
- **Nâng cao:**
  - NC1: % tip và tốc độ trung bình theo loại giá.
  - NC2: doanh thu tháng 5 so với tháng 6.
  - NC3: nhân tố làm tăng doanh thu mỗi chuyến.
  - NC4: MoM và YoY.
  - NC5a: bản đồ đón/trả.
  - NC5b: bảng quận × 12 tháng và xu hướng theo giờ.

## 2. Kiến trúc từ DDS tới dashboard

```
DDS (Fact_TaxiTrip + 7 Dim)                       dashboard/olap/rebuild_dds.py
   │  GROUP BY theo từng grain (DuckDB)
   ▼
Tầng OLAP: 4 cuboid + Dim (Parquet)               dashboard/olap/build_olap.py
   │  Parquet.Document, Import
   ▼
Mô hình ngữ nghĩa (TMDL): quan hệ, hierarchy, 101 measure DAX     NYC_Yellow_Taxi_Dashboard.SemanticModel/
   ▼
Report (PBIR): 11 trang, bookmark, theme, bản đồ TopoJSON         NYC_Yellow_Taxi_Dashboard.Report/
```

### 2.1 DDS
- DDS được dựng lại bằng chính SQL của pipeline `etl_taxi` (`TRANSFORM_SQL`, `INSERT_FACT_SQL`, `UPSERT_LOCATION_SQL` và các script trong `sql/`).
- Bảng Fact được tạo không có PK/FK để nạp nhanh và ít RAM. Kết quả vẫn khớp lượt chạy chính thức của nhóm:

  | Hạng mục | Số dòng |
  |---|---|
  | Parquet / stage / Fact | 89.892.322 / 89.892.263 / 89.892.258 |
  | Outlier / tiền âm / Flex Fare | 3.056.557 / 3.587.478 / 15.703.126 |
  | Khóa -1 | 0 |
  | Dim_Location | 266 |

### 2.2 Tầng OLAP tính sẵn
Fact có gần 90 triệu dòng. Nạp nguyên Fact vào Power BI ở chế độ Import thì vượt RAM của máy làm báo cáo. Vì vậy tầng trình bày đọc các bảng tổng hợp tính sẵn, đúng tinh thần cube "the aggregates are precalculated" (L5 slide 31–34) và ROLAP "store the totals (known as aggregates) in summary tables" (L5 slide 37). Mỗi bảng là một cuboid, tức một grouping set trong lưới GROUPING SETS / CUBE (L5 slide 60–72; VN Ch5 slide 9–13).

| Cuboid | Grain (khóa trỏ về Dim của DDS) | Số dòng | Độ đo |
|---|---|---|---|
| `Agg_Daily` | ngày đón × zone đón × hãng × thanh toán × loại giá × hồ sơ chuyến × cờ outlier × cờ tiền âm | 5.544.228 | số chuyến, số khách, quãng đường, thời gian, 9 khoản phí, total_amount |
| `Agg_Pickup_Hour` | ngày đón × giờ đón × zone đón × hãng | 4.128.824 | số chuyến, số khách, total_amount, các cột "hợp lệ" |
| `Agg_Dropoff_Hour` | ngày trả × giờ trả × zone trả | 3.134.080 | số chuyến, số khách |
| `Agg_Route_Month` | tháng đón × zone đón × zone trả × hãng | 1.370.801 | số chuyến, total_amount, các cột "hợp lệ" |

- "Hợp lệ" nghĩa là không outlier và không có tiền âm, theo hai cờ của luồng `trip_to_stage`.
- Mỗi cuboid được đối soát với Fact: tổng số chuyến bằng 89.892.258, tổng doanh thu lệch dưới 1 USD.
- Ba thuộc tính được suy ra thêm:
  - `Dim_Location.Area_km2`: diện tích zone (ST_Area trên EPSG:2263), dùng để tính mật độ.
  - `Dim_Route` (57.072 tuyến): nhãn "Zone A → Zone B" và quận hai đầu.
  - Cột `Month_Start` trong Dim_Date: dùng cho trục thời gian liên tục.
- Bốn cuboid dùng chung các Dim, nên mô hình là galaxy schema (L3 slide 49–51).

### 2.3 Mô hình ngữ nghĩa
- **Dimension:**
  - `Dim_Date` là date table, đã bỏ dòng -1. Có hai hierarchy: `Calendar` (Year → Quarter_Name → Month_Name → Full_Date) và `Week` (Year → Is_Weekend → Day_Of_Week_Name), đúng thứ tự mức trong report mục 4.2.
  - `Dim_Time`: hierarchy `Day Part` (Time_Of_Day_Bucket → Hour_24), sắp theo `Time_Of_Day_Sort`.
  - `Dim_Location`: hierarchy `Geography` (Borough_Name → Zone_Label). Cột `Zone_Label` là duy nhất (Corona 56 và 57 được tách nhãn). `Map_ID` khớp thuộc tính `LocationID` của TopoJSON.
  - `Dim_Vendor`: cột `Vendor_Group` gồm Creative Mobile Technologies, Curb Mobility; Myle Technologies và Helix gộp vào "Other" theo quyết định D3.
  - `Dim_PaymentType`: Thẻ, Tiền mặt, Flex Fare, Khác.
  - `Dim_RateCode`, `Dim_TripProfile`: giữ thứ tự mã gốc.

  Hierarchy có mức All mặc định theo đúng định nghĩa ở L5 slide 93.
- **Role-playing dimension:** `Dim_Date`, `Dim_Time` và `Dim_Location` đóng vai đón trong `Agg_Daily`, `Agg_Pickup_Hour`, `Agg_Route_Month`, và vai trả trong `Agg_Dropoff_Hour`. Nhờ vậy một slicer Quận lọc cùng lúc lượt đón và lượt trả của quận đó. Doanh thu luôn tính theo nơi đón.
- **Quan hệ:** 17 quan hệ many-to-one, lọc một chiều.
- **Bộ định tuyến cuboid (aggregate navigator):**
  - Measure ẩn `_Source` dùng `ISFILTERED` để biết truy vấn đang cần những chiều nào, rồi chọn cuboid nhỏ nhất có đủ các chiều đó:
    - lọc theo tuyến → `Agg_Route_Month`;
    - lọc theo giờ → `Agg_Pickup_Hour`;
    - còn lại → `Agg_Daily`.
  - Nếu không cuboid nào có đủ chiều (ví dụ tuyến kết hợp với ngày cụ thể, hoặc giờ kết hợp với thanh toán) thì measure trả BLANK, để không hiển thị số sai.
  - `Dropoffs` chỉ có ở `Agg_Dropoff_Hour`, nên trả BLANK khi bị lọc theo hãng, thanh toán, loại giá, hồ sơ chuyến hoặc tuyến.
- **Measure:** 100 measure DAX chia thành 10 thư mục. Đây là calculated member theo nghĩa `WITH MEMBER` của MDX (L5 slide 104–105, 111).

  | Thư mục | Nội dung chính |
  |---|---|
  | 1. Khối lượng | Số chuyến, Lượt đón, Lượt trả, Số khách, Chuyến bình quân/ngày, % chuyến trong ngày |
  | 2. Doanh thu | Doanh thu, DT mỗi chuyến, % tip (thẻ) |
  | 3. Vận hành | Tốc độ TB, Quãng đường TB, Thời gian TB |
  | 4. Không gian | Mật độ đón/trả (chuyến/km²/ngày), lớp mật độ 1–5, chỉ số doanh thu so với tháng trung bình của quận |
  | 5. So sánh kỳ | giá trị tháng trước và cùng kỳ năm trước, Δ% MoM, Δ% YoY, cảnh báo tăng trưởng |
  | 6. Thẻ KPI | dòng chữ "▲ +x% so với tháng trước · ▼ y% so với cùng kỳ", tiêu đề động |
  | 7. Màu | màu cố định theo quận, màu theo dấu của biến động, màu theo cỡ mẫu |
  | 8. Hai kỳ | kỳ gốc, kỳ so sánh, Δ doanh thu, câu kết luận |
  | 9. Cầu doanh thu | bốn hiệu ứng PVM, chênh lệch theo khoản phí |

- **Measure không cộng được:** các tỷ lệ là non-additive (L3 slide 42–45), nên luôn được tính lại từ tổng, không lấy trung bình của tỷ lệ:
  - `Revenue per Trip` = doanh thu hợp lệ / số chuyến hợp lệ.
  - `Tip % (card)` = Σtip / Σfare, chỉ tính chuyến trả thẻ và không outlier. Tiền tip trả bằng tiền mặt không được ghi nhận trong dữ liệu TLC. Cách tính này theo quyết định D8.
  - `Avg Speed (mph)` = Σquãng đường / (Σthời gian / 3600), chỉ tính chuyến không outlier.
  - `Mật độ` = lượt / số ngày / diện tích.

### 2.4 Cầu doanh thu giữa hai kỳ (NC2, NC3)
Ký hiệu:
- N là số chuyến hợp lệ, r là doanh thu hợp lệ mỗi chuyến.
- Nhóm i là một tổ hợp dải quãng đường × loại giá; sᵢ là tỷ trọng chuyến của nhóm i.
- Chỉ số 0 là kỳ gốc, 1 là kỳ so sánh.

| Thành phần | Công thức |
|---|---|
| Hiệu ứng số chuyến | (N₁ − N₀) · r₀ |
| Hiệu ứng cơ cấu chuyến | N₁ · Σᵢ (s₁ᵢ − s₀ᵢ) · r₀ᵢ |
| Hiệu ứng giá mỗi chuyến | N₁ · Σᵢ s₁ᵢ · (r₁ᵢ − r₀ᵢ) |
| Chuyến bất thường | (DT₁ − DT hợp lệ₁) − (DT₀ − DT hợp lệ₀) |

Bốn thành phần cộng lại đúng bằng ΔDT, không có phần dư. Cách tách này là phân tích price–volume–mix của kế toán quản trị, không có trong slide môn học; kết quả phụ thuộc vào việc chọn kỳ nào làm gốc. Với 2024-05 → 2024-06:

| Thành phần | USD |
|---|---|
| Hiệu ứng số chuyến | −5.480.170,58 |
| Hiệu ứng cơ cấu chuyến | +11.894,66 |
| Hiệu ứng giá mỗi chuyến | −1.054.895,86 |
| Chuyến bất thường (âm/outlier) | −285.029,21 |
| **ΔDT** | **−6.808.200,99** |

Kết luận trên dashboard: doanh thu tháng 6/2024 giảm 6,4% so với tháng 5/2024, phần lớn do số chuyến giảm. Kỳ gốc và kỳ so sánh chọn bằng hai bảng rời (`Base_Period`, `Compare_Period`), nên có thể so hai tháng bất kỳ, ví dụ 2025-05 với 2025-06.

## 3. Nguyên tắc trình bày

### 3.1 Cơ sở trong slide môn học
- Dashboard trả lời "Tell me a lot of things, but don't make me work too hard" (L5 slide 11; VN Ch6 slide 82). Mỗi trang vì vậy có một câu hỏi chính, tiêu đề nói thẳng nội dung, KPI đặt ở trên cùng.
- Dashboard là biểu diễn dữ liệu cấp cao bằng "charts, indicators, and color-coded maps" (VN Ch6 slide 91). Report tốt phải "Usable, Content Rich, Clean, Current, Interactive" (L5 slide 17).
- OLAP phải tương tác; chỉ đọc một chiều thì "Không là OLAP" (VN Ch5 slide 21–22). Người dùng xem tổng quan, so với kỳ trước, đi lên hoặc xuống phân cấp và đổi chiều phân tích (L5 slide 26). Lãnh đạo đi từ mức tổng hợp xuống chi tiết (VN Ch1 slide 16).
- Chọn biểu đồ theo mục đích (VN Ch6 slide 85):
  - so sánh, xếp hạng → cột/thanh;
  - diễn biến theo thời gian → đường;
  - tỉ trọng → cột chồng.

  Biểu đồ dùng để thấy xếp hạng, độ chênh lệch, chu kỳ theo thời gian (VN Ch6 slide 102).
- Bản đồ giúp hiểu dữ liệu nhanh hơn (VN Ch1 slide 9). Cảnh báo khi chỉ số vượt ngưỡng (VN Ch6 slide 94). KPI phản ánh mức hoàn thành mục tiêu (VN Ch6 slide 101).

### 3.2 Mark, kênh và idiom (nguồn ngoài)
Slide môn học không có phần mã hóa thị giác, nên phần này dựa trên Munzner (2014), Cleveland & McGill (1984), Few (2006) và Tufte (1983).
- **Expressiveness:** kênh phải khớp kiểu thuộc tính.
  - Thuộc tính định danh (quận, hãng, thanh toán) dùng hue.
  - Thuộc tính có thứ tự (tháng, giờ, dải quãng đường, nhóm khách) dùng vị trí hoặc độ sáng.
- **Effectiveness:** thuộc tính quan trọng nhất đặt lên kênh chính xác nhất.
  - Thứ hạng: vị trí trên trục chung > độ dài > góc > diện tích > độ sáng/độ bão hòa.
  - Vì vậy các so sánh chính đều dùng thanh, cột hoặc đường. Độ sáng chỉ dùng cho heatmap và bản đồ, là nơi cần thấy mẫu hình chứ không cần đọc số chính xác.
- **Những gì không dùng:**
  - pie nhiều lát (góc và diện tích xếp hạng thấp);
  - trục kép;
  - 3D;
  - bảng màu cầu vồng;
  - choropleth trên số tuyệt đối (zone lớn như JFK sẽ chiếm thị giác).
- **Trục:** thanh luôn bắt đầu từ 0. Trục giá trị của biểu đồ đường được phép không bắt đầu từ 0.
- **Data-ink:** bỏ gridline phụ, bỏ nhãn trục khi đã có nhãn dữ liệu, bỏ legend khi tiêu đề đã nói rõ màu.

### 3.3 Hệ màu

| Vai trò | Màu | Ghi chú |
|---|---|---|
| Quận (định danh, cố định trên mọi trang) | Manhattan `#0072B2`, Brooklyn `#E69F00`, Queens `#009E73`, Bronx `#CC79A7`, Staten Island `#56B4E9`, EWR `#D55E00`, Unknown `#999999` | Okabe–Ito, an toàn cho người mù màu. Gán bằng measure `Color Borough` để màu không đổi khi thứ tự thay đổi |
| Hãng | CMT `#332288`, Curb (VTS) `#44AA99`, Khác `#DDCC77` | bộ màu Tol muted, khác bộ màu quận để không nhầm nghĩa |
| Thanh toán | Thẻ `#0077BB`, Tiền mặt `#EE7733`, Flex Fare `#009988`, Khác `#AA4499` | bộ màu Tol vibrant |
| Tuần tự (heatmap, bản đồ, ma trận) | YlOrBr 5 lớp: `#FFFFD4`, `#FED98E`, `#FE9929`, `#D95F0E`, `#993404` | ColorBrewer; càng đậm giá trị càng lớn |
| Phân kỳ | `#EF8A62` – `#F7F7F7` – `#67A9CF` | điểm giữa là mức trung bình của chính quận |
| Tốt / xấu | `#2166AC` / `#B2182B`, luôn kèm ▲▼ và dấu ± | không dùng cặp đỏ – xanh lá |
| Năm trước | xám `#A6A6A6`; năm nay xanh đậm `#1F3B57` | quy ước IBCS |
| Cỡ mẫu nhỏ (< 1.000 chuyến) | xám `#BBBBBB` | báo tỷ lệ kém tin cậy |
| Nền trang / thẻ / chữ | `#F3F2F1` / `#FFFFFF` / `#252423` | chữ phụ `#605E5C` |

### 3.4 Bố cục
- Canvas 1280 × 720. Lề 16 px, khoảng cách giữa các khung 12 px.
- Mọi trang chính có cùng khung:
  - hàng trên cùng là tiêu đề và thanh chuyển trang;
  - hàng thứ hai là slicer và nút "Xóa bộ lọc";
  - phần thân bên dưới.
- Thứ tự đọc theo quy tắc 3-30-300: KPI và xu hướng ở trên bên trái (3 giây), biểu đồ so sánh ở giữa (30 giây), bảng chi tiết ở dưới hoặc bên phải (300 giây). Chi tiết sâu hơn đẩy sang drill-through và tooltip.
- Gom nhóm theo Gestalt: mỗi visual nằm trong một thẻ nền trắng; các nhóm cách nhau bằng khoảng trắng thay vì đường kẻ.
- Tiêu đề nêu nội dung. Subtitle ghi đơn vị, bộ lọc và cách tương tác, ví dụ "Drill Năm → Quý → Tháng → Ngày · chuột phải một ngày → Chi tiết ngày".
- Số rút gọn dạng K/M/bn. Thứ tự ngày, tháng, buổi, dải quãng đường theo thứ tự tự nhiên (sort by column), không theo bảng chữ cái.

### 3.5 Khả năng truy cập
- Mọi visual có alt text.
- Không dùng màu làm kênh duy nhất: biến động có thêm ▲▼ và dấu ±; đường Số khách dùng nét đứt; tooltip không chứa thông tin bắt buộc.
- Chữ chính `#252423` trên nền trắng có độ tương phản trên 4,5:1.
- Slicer giữ cùng vị trí và kiểu dáng trên mọi trang.

## 4. Thiết kế từng trang

### Trang 1. Tổng quan (CB1, CB6)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| 5 thẻ KPI: số chuyến, số khách, doanh thu, DT mỗi chuyến, % tip | Số lớn; subtitle dạng "▲ 2,3% so với tháng trước · ▼ 1,1% so với cùng kỳ" (% tip tính theo điểm %), màu theo dấu | Roll-up về mức All (L5 slide 41) | Subtitle hiện khi chọn đúng một năm hoặc một tháng |
| Số chuyến và số khách theo thời gian | Đường → vị trí trên trục thời gian chung; số khách nét đứt | Drill-down Năm → Quý → Tháng → Ngày (L5 slide 45–47, 55; VN Ch5 slide 28, 33) | Chuột phải một ngày → trang Chi tiết ngày |
| Doanh thu theo quận đón → zone | Thanh ngang sắp giảm dần → độ dài; hue cố định theo quận | Drill-down Quận → Zone | Chuột phải một zone → trang Chi tiết zone |

### Trang 2. Thời gian đón và trả (CB1, CB4)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| Lượt đón / lượt trả bình quân mỗi ngày theo thứ × giờ | Heatmap (ma trận 7 × 24) → độ sáng tuần tự YlOrBr | Pivot hai chiều thứ và giờ (L5 slide 53); role-playing đón/trả | Ô "Pickup or Dropoff" (field parameter, chọn một) đổi giá trị giữa lượt đón và lượt trả; lọc theo năm, tháng, quận |
| Lượt đón và lượt trả theo khung giờ | Cột cụm → độ dài; đón xanh đậm, trả hồng | Drill-down Buổi → Giờ; role-playing đón/trả | |
| Bình quân mỗi ngày: ngày thường và cuối tuần | Cột cụm, chia cho số ngày để so công bằng | Drill-down Năm → Loại ngày → Thứ | |
| Lượt đón và lượt trả theo tháng trong năm | Đường → vị trí | Roll-up các năm theo tháng | Chọn năm ở slicer để xem riêng |

### Trang 3. Hiệu suất theo khu vực và hãng (CB2, CB6)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| Slicer Năm, Tháng, Quận, Hãng, Ngày (khoảng), Giờ | | Dice: ràng buộc nhiều chiều cùng lúc để cố định "một thời điểm" (L5 slide 51, 58; VN Ch5 slide 28, 38) | Năm, Tháng, Quận, Hãng đồng bộ với các trang khác |
| Top 10 tuyến đông nhất | Thanh ngang chồng, rộng hết trang, sắp giảm dần; màu theo loại tuyến (trong cùng zone / trong cùng quận / liên quận) | Xếp hạng Top N, tương ứng `TopCount` (L5 slide 103) | Không nhận bộ lọc ngày và giờ, vì cuboid tuyến ở grain tháng (ghi trong subtitle) |
| Doanh thu theo quận đón → zone, tách theo hãng | Ma trận quận × hãng, có cột Total. Dùng ma trận thay cho thanh vì Manhattan lớn gấp hàng chục lần các quận khác, thanh của các quận nhỏ gần như không thấy | Drill-down Quận → Zone (nút +) | |
| Bảng hiệu suất | Bảng (không data bar): doanh thu, số chuyến, DT mỗi chuyến, quãng đường TB, tốc độ TB; cùng chiều cao và bề rộng với ma trận bên trái | Pivot / đổi chiều phân tích bằng field parameter "Analyze By": Quận, Hãng, Nhóm thanh toán, Loại giá, Dải quãng đường, Nhóm khách (L5 slide 26, 53) | Chọn chiều ở ô góc phải |

### Trang 4. Thanh toán và hồ sơ chuyến (CB3, CB5, NC1)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| Số chuyến theo hình thức thanh toán và quận đón | Ma trận quận × nhóm thanh toán, giá trị là số chuyến tuyệt đối (đề hỏi số chuyến); nền trắng → cam theo `% of Trips` | Slice theo quận; drill-down Quận → Zone (nút +) | Bấm một quận để lọc biểu đồ xu hướng bên dưới |
| Tỷ trọng thanh toán theo tháng | Đường % → vị trí | Drill-down Năm → Quý → Tháng | |
| Số chuyến: loại giá → dải quãng đường × nhóm khách | Ma trận, nhóm khách ở cột để làm trục chính; nền tuần tự theo tỷ trọng trong loại giá, vì Giá tiêu chuẩn chiếm hơn 76% chuyến | Drill-down Loại giá → Dải quãng đường (nút +) | |
| % tip theo loại giá | Thanh ngang, trục tự động. Bỏ "Đi nhóm" (127 chuyến, chỉ 5 chuyến trả thẻ, % tip 257,7%) và "Null/không xác định" bằng bộ lọc cấp visual | Measure tính lại từ tổng | Cùng thứ tự và cùng bộ lọc loại giá với biểu đồ tốc độ để đọc ngang |
| Tốc độ trung bình theo loại giá | Thanh ngang, mph; tô xám theo cỡ mẫu | Measure tính lại từ tổng | |

Hai biểu đồ NC1 đặt cạnh nhau, không gộp thành một biểu đồ trục kép.

### Trang 5. Tăng trưởng (NC4)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| 5 thẻ KPI | Số lớn + subtitle ▲▼ MoM và YoY | Time intelligence: DATEADD, SAMEPERIODLASTYEAR | Chọn một tháng ở slicer để xem biến động của tháng đó |
| Doanh thu theo tháng: 2025 so với 2024 | Đường; 2024 xám, 2025 xanh đậm và nét dày hơn | Pivot năm thành series | Tooltip trang "Tooltip tháng" |
| Δ% so với cùng kỳ năm trước | Cột → độ dài từ 0; xanh tăng, đỏ giảm | Lọc năm 2025 (2024 không có năm trước) | |
| Δ% so với tháng trước | Cột; màu theo dấu | Drill-down Năm → Quý → Tháng | |
| Bảng tăng trưởng theo tháng | Bảng; chữ Δ% tô màu theo dấu; cột "Cảnh báo" khi doanh thu giảm hơn 10% | Alert theo ngưỡng (VN Ch6 slide 94) | |

### Trang 6. Nguyên nhân thay đổi doanh thu (NC2, NC3)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| Slicer Kỳ gốc, Kỳ so sánh | Hai bảng rời, mặc định 2024-05 và 2024-06 | | Chọn hai tháng bất kỳ |
| 5 thẻ KPI: DT kỳ gốc, DT kỳ so sánh, chênh lệch, Δ% số chuyến, Δ% DT mỗi chuyến | Màu theo dấu | | |
| Cầu doanh thu theo hiệu ứng PVM | Waterfall → độ dài nối tiếp; xanh tăng, đỏ giảm, tổng xám; tiêu đề là câu kết luận sinh bằng DAX | Phân rã ΔDT (mục 2.4); câu hỏi "what happened and why" của OLAP (L5 slide 11; VN Ch1 slide 17) | Nút bookmark chuyển giữa 3 khung bên trái |
| Cầu doanh thu theo khoản phí | Waterfall: cước, phụ phí, thuế MTA, tip, cầu đường, phí cải thiện, phí tắc nghẽn, phí sân bay, phí vùng CBD | | Bookmark "Theo khoản phí" |
| Chênh lệch doanh thu nằm ở đâu | Decomposition tree, phân tích Δ DT hai kỳ | Drill-down tự do theo quận, hãng, thanh toán, loại giá, dải quãng đường | Bookmark "Tách theo chiều"; bấm + để tách |
| Doanh thu mỗi chuyến thay đổi ở khoản phí nào? | Thanh ngang sắp theo giá trị, có trục với vạch 0; xanh tăng, đỏ giảm. Tính trên chuyến hợp lệ như thẻ DT mỗi chuyến; dòng "Other difference" là phần `total_amount` không khớp tổng các khoản phí, nên các dòng cộng lại đúng bằng Δ DT mỗi chuyến (2024-05 → 06: −0,305 USD, trong đó cước −0,19) | Trả lời NC3: khoản phí nào làm DT mỗi chuyến thay đổi | |

### Trang 7. Bản đồ mật độ và xu hướng (NC5a, NC5b)
| Visual | Idiom → mark, kênh | Phép OLAP | Tương tác |
|---|---|---|---|
| Mật độ đón khách, mật độ trả khách | Hai Shape Map (TopoJSON 263 zone, WGS84) đặt cạnh nhau; màu là lớp phân vị 1–5 của chuyến/km²/ngày, thang YlOrBr | Role-playing: zone đón và zone trả; slice theo năm, tháng, quận | Hai bản đồ không lọc chéo nhau; tooltip trang "Tooltip zone"; chuột phải zone → Chi tiết zone |
| Xu hướng theo giờ trong ngày, mỗi quận một đường | Đường → vị trí; hue theo quận | Pivot chỉ số bằng field parameter "Select Metric": Share of Day, Pickups, Total Revenue, Revenue per Trip, Avg Speed (mph) | Mặc định "Share of Day" để so hình dạng giữa các quận có quy mô rất khác nhau |
| Doanh thu theo quận × 12 tháng (triệu USD) | Ma trận; nền phân kỳ theo chỉ số doanh thu tháng / tháng trung bình của chính quận (0,85 – 1,0 – 1,15) | Drill-down Quận → Zone | Bấm + để xem zone |

Bản đồ dùng mật độ đã chuẩn hóa theo diện tích và số ngày, không dùng số chuyến tuyệt đối. Màu chia theo phân vị để vài zone cực lớn ở Manhattan và sân bay không nén cả thang màu. Ma trận dùng thang màu theo từng quận, vì Manhattan lớn hơn các quận khác hàng chục lần; nếu dùng thang chung thì các quận khác gần như trắng.

### Trang drill-through và tooltip
| Trang | Nội dung | Ghi chú |
|---|---|---|
| D1. Chi tiết zone | Tiêu đề động (zone · quận · vùng dịch vụ); 5 KPI; đón/trả theo tháng; hồ sơ theo giờ; 10 điểm đến phổ biến; cơ cấu thanh toán | Nhận ngữ cảnh từ `Zone_Label` hoặc `Map_ID`; có nút "← Quay lại" |
| D2. Chi tiết ngày | Tiêu đề "Day dd/MM/yyyy · thứ"; KPI; lượt đón/trả theo giờ so với bình quân các ngày cùng thứ trong năm (đường xám nét đứt); doanh thu theo quận | Nhận ngữ cảnh từ `Full_Date` |
| T1. Tooltip zone | Tên zone, lượt đón, mật độ, sparkline đón/trả theo 24 tháng | 320 × 240 |
| T2. Tooltip tháng | Doanh thu, số chuyến, DT mỗi chuyến, % tip của tháng đang trỏ | 320 × 240 |

Drill-through và tooltip là phần "chi tiết khi cần" (details on demand). Slide môn học không có drill-through; cách làm theo tài liệu Microsoft Learn.

## 5. Tổng hợp tương tác

| Tương tác | Cách làm | Phép OLAP và nguồn |
|---|---|---|
| Drill-down / roll-up | Hierarchy trên trục, nút mũi tên của visual | L5 slide 41–47, 54–55; VN Ch5 slide 27–28, 33 |
| Slice / dice | Slicer Năm, Tháng, Quận, Hãng đồng bộ giữa các trang; thêm Ngày, Giờ ở trang 3; bộ lọc cấp report Năm ∈ {2024, 2025} | L5 slide 49–51, 56–58; VN Ch5 slide 28, 38 |
| Pivot / đổi chiều | Field parameter "Analyze By" (trang 3) và "Select Metric" (trang 7) | L5 slide 26, 53, 57; VN Ch5 slide 27 |
| Top N | Bộ lọc Top N trên tuyến và điểm đến | `TopCount`, L5 slide 103 |
| Drill-through | Trang Chi tiết zone, Chi tiết ngày | Không có trong slide; Microsoft Learn |
| Tooltip | Trang Tooltip zone, Tooltip tháng | Không có trong slide; Microsoft Learn |
| Cross-filter | Bấm một phần tử để lọc các visual khác. Tắt lọc chéo ở những chỗ khác grain: hai bản đồ đón/trả; slicer ngày, giờ với Top 10 tuyến | Liên kết các view |
| Bookmark | 3 bookmark ở trang 6 (PVM, khoản phí, decomposition tree) | |
| Nút | Thanh chuyển trang, "Xóa bộ lọc" trên mọi trang, "← Quay lại" ở trang drill-through | L1 slide 5–6 có nút "Reset Filters" trong ví dụ |

## 6. Kiểm chứng số liệu
- Một tệp đáp án (`warehouse/olap/_dap_an.json`) được tính thẳng từ DDS bằng DuckDB. Các measure DAX chạy qua cổng Analysis Services của Power BI Desktop được so với tệp này:

  | Hạng mục | Kết quả |
  |---|---|
  | Tổng số chuyến / số khách | 89.892.258 / 97.536.631 |
  | Doanh thu | 2.456.933.304,36 USD |
  | % tip (thẻ) | 22,03% |
  | 24 tháng (số chuyến, doanh thu, DT mỗi chuyến) | khớp từng tháng |
  | 7 loại giá (% tip, tốc độ) | khớp |
  | Doanh thu theo quận tháng 06/2024 | khớp |
  | Lượt đón = Số chuyến | 89.892.258 |

- Cầu doanh thu 2024-05 → 2024-06: tổng bốn hiệu ứng trừ ΔDT bằng 0.
- Bộ định tuyến trả BLANK đúng ở ba ca kiểm tra: tuyến + ngày cụ thể; giờ + thanh toán; lượt trả + hãng.

## 7. Ghi chú dữ liệu và giới hạn
- **Lượt trả sang năm 2026:** có 774 chuyến đón ngày 31/12/2025 nhưng trả sau nửa đêm, tức ngày 01/01/2026. Report có bộ lọc Năm ∈ {2024, 2025}, nên trên dashboard Lượt trả = 89.891.484, ít hơn Lượt đón 774.
- **Doanh thu tính theo nơi đón** (câu hỏi Q5 trong báo cáo phân tích yêu cầu).
- **Quận Unknown** gồm các zone 264, 265 không có ranh giới. Hai zone này có trong bảng và biểu đồ nhưng không hiện trên bản đồ.
- **Phí vùng CBD** (`cbd_congestion_fee`) bắt đầu thu từ tháng 01/2025. Khoản này bằng 0 khi so hai tháng của năm 2024.
- **Grain tháng của cuboid tuyến:** Top N tuyến không lọc được theo ngày hoặc giờ. Đây là đánh đổi để giữ file nhỏ; subtitle của visual ghi rõ điều này.
- **Lượt trả và các chiều khác:** lượt trả không tách được theo hãng, thanh toán, loại giá, hồ sơ chuyến, vì cuboid trả không chứa các chiều này. Visual sẽ để trống thay vì hiện số sai.
- **Tiếng Anh và nhãn "0 mi":** dashboard dùng tiếng Anh, tên cột theo DDS. ETL đặt nhãn tiếng Việt cho `RateCode_Name`, `Payment_Type_Name`, `Passenger_Group`, `Distance_Band` (`sql/seed_dds_dimensions.sql`); `build_olap.py` dịch sang tiếng Anh theo mã, ví dụ "0 dặm (Không hợp lệ)" (`trip_distance <= 0`) thành "0 mi". Mã và số liệu không đổi.
- **Định dạng số** theo cài đặt vùng của Windows trên máy mở file. Vài dòng chữ sinh bằng DAX (`Two-Period Summary`, subtitle KPI) dùng culture của model (en-US), nên trên máy đặt vùng Việt Nam có thể thấy dấu thập phân khác với các con số bên cạnh.

## 8. Nguồn

### 8.1 Slide môn học CSC12107
| Nội dung | Slide |
|---|---|
| Phân loại ứng dụng BI; dashboard "don't make me work too hard" | L5 slide 10–11; VN Ch6 slide 82–83 |
| Report, đặc tính report tốt, loại biểu đồ trong report | L5 slide 16–17; VN Ch5 slide 26; VN Ch6 slide 84 |
| Ví dụ dashboard Power BI, tương tác filter/slice/drill, đổi chiều | L5 slide 19–26; L1 slide 5–6 |
| Cube, aggregate tính sẵn, ROLAP summary table, HOLAP | L5 slide 31–37; VN Ch5 slide 9–13, 23–24 |
| Roll-up, drill-down, slice, dice, pivot | L5 slide 41–58; VN Ch5 slide 27–28, 33, 38 |
| GROUPING SETS / ROLLUP / CUBE | L5 slide 60–72 |
| Hierarchy, mức All | L5 slide 93–94; VN Ch5 slide 32 |
| ORDER, Filter, TopCount, WITH MEMBER | L5 slide 98–105, 111 |
| OLAP phải tương tác; trực quan cho người không chuyên | VN Ch5 slide 12, 20–22 |
| Chọn loại biểu đồ; vai trò của biểu đồ | VN Ch6 slide 85, 98, 102 |
| Dashboard, color-coded maps, alert, KPI, lợi ích BI | VN Ch6 slide 91–94, 97, 101 |
| Trực quan hóa, bản đồ GIS, đi từ tổng hợp xuống chi tiết, nhu cầu chẩn đoán | VN Ch1 slide 9, 16–17, 47, 51, 53; L1 slide 35 |
| Cấp phân tích, người dùng BI, giao diện | L1 slide 11, 14, 16–17, 21, 27–28, 31, 37–38, 41 |
| Measure non-additive, calculated measure, galaxy schema | L3 slide 42–46, 49–51 |

### 8.2 Nguồn ngoài (trực quan hóa và Power BI)
- T. Munzner, *Visualization Analysis and Design*, CRC Press, 2014, chương 5, 6, 10 (marks, channels, expressiveness, effectiveness, màu). Slide tóm tắt: https://www.cs.ubc.ca/~tmm/courses/547-20/slides/marks.pdf
- W. S. Cleveland, R. McGill, "Graphical Perception", *JASA* 79(387), 1984.
- B. Shneiderman, "The Eyes Have It", IEEE VL 1996 (overview, zoom, filter, details on demand).
- S. Few, *Information Dashboard Design*, 2006; "Common Pitfalls in Dashboard Design"; "Bullet Graph Design Specification" (perceptualedge.com).
- E. Tufte, *The Visual Display of Quantitative Information*, 1983 (data-ink, chartjunk).
- P. Isenberg và cộng sự, "A Study on Dual-Scale Data Charts", IEEE TVCG 2011.
- D. Borland, R. Taylor, "Rainbow Color Map (Still) Considered Harmful", IEEE CG&A 2007.
- M. Okabe, K. Ito, *Color Universal Design* (jfly.uni-koeln.de/color); P. Tol, *Colour Schemes* (sronpersonalpages.nl/~pault); ColorBrewer (colorbrewer2.org).
- IBCS, quy ước kỳ thực tế / kỳ trước (ibcs.com).
- Axis Maps, *Choropleth Maps* (axismaps.com/guide/choropleth).
- SQLBI, "Introducing the 3-30-300 rule for better reports" (sqlbi.com).
- W3C, WCAG 2.1, tiêu chí 1.4.3 và 1.4.11.
- Microsoft Learn: Tips for designing a great dashboard; Design accessible reports; Drillthrough; Report page tooltips; Field parameters; Visual interactions; Decomposition tree; Shape Map.
- NYC TLC, *Data Dictionary – Yellow Taxi Trip Records* (tip tiền mặt không được ghi nhận).
