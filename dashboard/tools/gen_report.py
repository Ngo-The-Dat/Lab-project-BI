"""Sinh report Power BI dạng PBIR cho dashboard NYC Yellow Taxi.

Ghi ra:
  dashboard/NYC_Yellow_Taxi_Dashboard.Report/   (trang, visual, bookmark, theme, bản đồ)
  dashboard/NYC_Yellow_Taxi_Dashboard.pbip

Mở file .pbip bằng Power BI Desktop, bấm Refresh, rồi File > Save As để có .pbix.

  python dashboard/tools/gen_report.py
"""
import hashlib
import json
import shutil
import uuid
from pathlib import Path

DASH = Path(__file__).resolve().parents[1]
REPO = DASH.parent
NAME = "NYC_Yellow_Taxi_Dashboard"
RPT = DASH / f"{NAME}.Report"
DEF = RPT / "definition"
OLAP = REPO / "warehouse" / "olap"
DESKTOP_THEMES = Path(r"C:\Program Files\Microsoft Power BI Desktop\bin\WebView2Resources"
                      r"\minerva\sharedresources\BaseThemes")
BASE_THEME = "Fluent2-CY26SU09"
THEME_FILE = "NYC_Taxi_Theme.json"
MAP_FILE = "taxi_zones.topojson"
THEME_VERSION = {"visual": "2.13.0", "report": "3.4.0", "page": "2.3.1"}

S = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
SCH = {
    "visual": f"{S}/visualContainer/2.13.0/schema.json",
    "page": f"{S}/page/2.1.0/schema.json",
    "pages": f"{S}/pagesMetadata/1.1.0/schema.json",
    "report": f"{S}/report/3.3.0/schema.json",
    "version": f"{S}/versionMetadata/1.0.0/schema.json",
    "bookmark": f"{S}/bookmark/2.1.0/schema.json",
    "bookmarks": f"{S}/bookmarksMetadata/1.0.0/schema.json",
}
MT = "_Chỉ số"  # bảng chứa measure

# ---------------------------------------------------------------------------
# Hệ màu (xem THIET_KE_DASHBOARD.md mục Màu sắc)
# ---------------------------------------------------------------------------
INK, INK2, GRID, BORDER, PAGE_BG = "#252423", "#595959", "#EDEBE9", "#E1DFDD", "#F3F2F1"
NAVY, ROSE, PY_GREY = "#1F3B57", "#BB5566", "#A6A6A6"
GOOD, BAD = "#2166AC", "#B2182B"
BOROUGH = {"Manhattan": "#0072B2", "Brooklyn": "#E69F00", "Queens": "#009E73", "Bronx": "#CC79A7",
           "Staten Island": "#56B4E9", "EWR": "#D55E00", "Unknown": "#999999"}
VENDOR = {"CMT": "#332288", "Curb (VTS)": "#44AA99", "Khác": "#DDCC77", "Không xác định": "#BBBBBB"}
PAYMENT = {"Thẻ tín dụng": "#0077BB", "Tiền mặt": "#EE7733", "Flex Fare": "#009988",
           "Khác": "#AA4499", "Không xác định": "#BBBBBB"}
YEAR = {2024: PY_GREY, 2025: NAVY}
YLORBR = ["#FFFFD4", "#FED98E", "#FE9929", "#D95F0E", "#993404"]
# số chữ số thập phân trên thẻ KPI (đơn vị tự động K/M/bn)
PREC = {"Số chuyến": 2, "Số khách": 2, "Doanh thu": 2, "DT mỗi chuyến": 2, "% tip (thẻ)": 1,
        "DT kỳ gốc": 2, "DT kỳ so sánh": 2, "Δ DT hai kỳ": 2, "Lượt đón": 2, "Lượt trả": 2}


# ---------------------------------------------------------------------------
# Biểu thức truy vấn và định dạng
# ---------------------------------------------------------------------------
def hid(*parts):
    return hashlib.sha1("/".join(map(str, parts)).encode("utf-8")).hexdigest()[:20]


def lit(v):
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, int):
        s = f"{v}L"
    elif isinstance(v, float):
        s = f"{v:g}D"
    else:
        s = "'" + str(v).replace("'", "''") + "'"
    return {"Literal": {"Value": s}}


def E(v):
    return {"expr": lit(v)}


def D(x):
    return {"expr": {"Literal": {"Value": f"{x:g}D"}}}


def SR(t):
    return {"SourceRef": {"Entity": t}}


def COL(t, c):
    return {"Column": {"Expression": SR(t), "Property": c}}


def MS(m, t=MT):
    return {"Measure": {"Expression": SR(t), "Property": m}}


def HL(t, h, lv):
    return {"HierarchyLevel": {"Expression": {"Hierarchy": {"Expression": SR(t), "Hierarchy": h}}, "Level": lv}}


def fill(hexc):
    return {"solid": {"color": E(hexc)}}


def fill_m(m):
    return {"solid": {"color": {"expr": MS(m)}}}


def P(sel=None, **props):
    d = {"properties": props}
    if sel:
        d["selector"] = sel
    return d


WILD = {"data": [{"dataViewWildcard": {"matchingOption": 1}}]}


def sel_m(m, t=MT):
    return {"metadata": f"{t}.{m}"}


def sel_v(t, c, v):
    return {"data": [{"scopeId": {"Comparison": {"ComparisonKind": 0, "Left": COL(t, c), "Right": lit(v)}}}]}


def ref(field):
    if "Column" in field or "Measure" in field:
        x = field.get("Column") or field.get("Measure")
        t = x["Expression"]["SourceRef"]["Entity"]
        return f"{t}.{x['Property']}", x["Property"]
    x = field["HierarchyLevel"]
    h = x["Expression"]["Hierarchy"]
    t = h["Expression"]["SourceRef"]["Entity"]
    return f"{t}.{h['Hierarchy']}.{x['Level']}", f"{h['Hierarchy']} {x['Level']}"


def proj(field, active=None, name=None):
    q, n = ref(field)
    p = {"field": field, "queryRef": q, "nativeQueryRef": n}
    if name:
        p["displayName"] = name
    if active is not None:
        p["active"] = active
    return p


def m(*names):
    return [proj(MS(n)) for n in names]


def c(t, *cols, name=None):
    return [proj(COL(t, x), name=name) for x in cols]


def hier(t, h, levels, open_to=1):
    """Hierarchy trên trục; open_to = số mức đang mở (expand) khi mở trang."""
    return [proj(HL(t, h, lv), active=True) if i < open_to else proj(HL(t, h, lv)) for i, lv in enumerate(levels)]


def matrix_rows(t, h, levels):
    """Hierarchy ở Rows của matrix: mức đầu hiện, các mức sau thu gọn (bấm + để mở)."""
    return [proj(HL(t, h, lv), active=i == 0) for i, lv in enumerate(levels)]


def collapsed(area_or_levels, role="Rows"):
    """expansionStates: mọi mức thu gọn, mức đầu ghim (giống khi lưu từ Power BI Desktop)."""
    if isinstance(area_or_levels, tuple):
        t, h, levels = area_or_levels
        refs = [f"{t}.{h}.{lv}" for lv in levels]
    else:
        refs = area_or_levels
    lv = [{"queryRefs": [r], "isCollapsed": True, **({"isPinned": True} if i == 0 else {})}
          for i, r in enumerate(refs)]
    return [{"roles": [role], "levels": lv, "root": {}}]


CAL = ("Dim_Date", "Phân cấp lịch", ["Năm", "Quý", "Tháng", "Ngày"])
WEEK = ("Dim_Date", "Phân cấp tuần", ["Năm", "Loại ngày", "Thứ"])
HOURS = ("Dim_Time", "Phân cấp khung giờ", ["Buổi", "Giờ"])
AREA = ("Dim_Location", "Phân cấp khu vực", ["Quận", "Tên zone"])


def flt_in(t, col_, values, key):
    src = {"Column": {"Expression": {"SourceRef": {"Source": "x"}}, "Property": col_}}
    return {"name": hid("filter", key), "field": COL(t, col_), "type": "Categorical",
            "filter": {"Version": 2, "From": [{"Name": "x", "Entity": t, "Type": 0}],
                       "Where": [{"Condition": {"In": {"Expressions": [src],
                                                       "Values": [[lit(v)] for v in values]}}}]}}


def flt_top(t, col_, n, by, key):
    src = {"Column": {"Expression": {"SourceRef": {"Source": "x"}}, "Property": col_}}
    sub = {"Version": 2,
           "From": [{"Name": "x", "Entity": t, "Type": 0}, {"Name": "m", "Entity": MT, "Type": 0}],
           "Select": [dict(src, Name="field")],
           "OrderBy": [{"Direction": 2,
                        "Expression": {"Measure": {"Expression": {"SourceRef": {"Source": "m"}}, "Property": by}}}],
           "Top": n}
    return {"name": hid("filter", key), "field": COL(t, col_), "type": "TopN",
            "filter": {"Version": 2,
                       "From": [{"Name": "subquery", "Expression": {"Subquery": {"Query": sub}}, "Type": 2},
                                {"Name": "x", "Entity": t, "Type": 0}],
                       "Where": [{"Condition": {"In": {"Expressions": [src],
                                                       "Table": {"SourceRef": {"Source": "subquery"}}}}}]}}


# ---------------------------------------------------------------------------
# Visual
# ---------------------------------------------------------------------------
def frame(title=None, sub=None, title_m=None, sub_m=None, sub_color_m=None, alt=None, tooltip=None,
          link=None, show_title=True, background=None, border=None):
    o = {}
    t = {"show": E(show_title)}
    if title:
        t["text"] = E(title)
    if title_m:
        t["text"] = {"expr": MS(title_m)}
    o["title"] = [P(**t)]
    if sub or sub_m:
        s = {"show": E(True), "text": {"expr": MS(sub_m)} if sub_m else E(sub)}
        if sub_color_m:
            s["fontColor"] = fill_m(sub_color_m)
        o["subTitle"] = [P(**s)]
    else:
        o["subTitle"] = [P(show=E(False))]
    alt = alt or " ".join(x for x in (title, sub) if x)
    if alt:
        o["general"] = [P(altText=E(alt))]
    if tooltip:
        o["visualTooltip"] = [P(show=E(True), type=E("ReportPage"), section=E(tooltip))]
    if link:
        o["visualLink"] = [P(**link)]
    if background is False:
        o["background"] = [P(show=E(False))]
    if border is False:
        o["border"] = [P(show=E(False))]
    return o


def V(vtype, roles=None, objects=None, cobj=None, sort=None, sync=None, field_params=None, drill=True,
      expansion=None):
    v = {"visualType": vtype}
    if roles:
        qs = {role: {"projections": projs} for role, projs in roles.items()}
        for role, fp in (field_params or {}).items():
            qs[role]["fieldParameters"] = fp
        q = {"queryState": qs}
        if sort:
            q["sortDefinition"] = {"sort": [{"field": f, "direction": d} for f, d in sort], "isDefaultSort": False}
        v["query"] = q
    if expansion:
        v["expansionStates"] = expansion
    if objects:
        v["objects"] = objects
    if cobj:
        v["visualContainerObjects"] = cobj
    if sync:
        v["syncGroup"] = {"groupName": sync, "fieldChanges": True, "filterChanges": True}
    if drill and roles:
        v["drillFilterOtherVisuals"] = True
    return v


def textbox(lines):
    paras = []
    for text, size, bold, color in lines:
        style = {"fontSize": f"{size}pt", "color": color}
        if bold:
            style["fontWeight"] = "bold"
        paras.append({"textRuns": [{"value": text, "textStyle": style}]})
    return V("textbox", objects={"general": [P(paragraphs=paras)]}, cobj=frame(show_title=False, alt=lines[0][0]))


def slicer(field, label, sync=None, mode="Dropdown", single=False, preselect=None, preselect_col=None):
    objs = {"data": [P(mode=E(mode))],
            "header": [P(show=E(True), fontColor=fill(INK2), textSize=D(9))],
            "items": [P(fontColor=fill(INK), textSize=D(10))]}
    if mode != "Between":
        objs["selection"] = [P(singleSelect=E(single), selectAllCheckboxEnabled=E(not single))]
    if preselect is not None:
        t = field["Column"]["Expression"]["SourceRef"]["Entity"]
        col_ = preselect_col or field["Column"]["Property"]
        objs["general"] = [P(filter={"filter": flt_in(t, col_, [preselect], "pre")["filter"]})]
    return V("slicer", {"Values": [proj(field, active=True, name=label)]}, objs,
             frame(show_title=False, alt=f"Bộ lọc {label}"), sync=sync, drill=False)


def button(text, link, icon="blank", primary=False):
    fg, bg = ("#FFFFFF", NAVY) if primary else (INK, "#FFFFFF")
    objs = {
        "icon": [P(show=E(icon != "blank")), P(sel={"id": "default"}, shapeType=E(icon), lineColor=fill(fg))],
        "text": [P(show=E(True)), P(sel={"id": "default"}, text=E(text), fontColor=fill(fg), fontSize=D(10))],
        "fill": [P(show=E(True)), P(sel={"id": "default"}, fillColor=fill(bg), transparency=D(0))],
        "outline": [P(show=E(True)), P(sel={"id": "default"}, lineColor=fill("#C8C6C4"), weight=D(1),
                                       roundEdge=D(6))],
    }
    return V("actionButton", objects=objs, cobj=frame(show_title=False, alt=text, link=link,
                                                       background=False, border=False))


def card(measure, title, sub=None, sub_m=None, sub_color_m=None, color=INK, color_m=None, size=22, alt=None,
         precision=None):
    labels = {"color": fill_m(color_m) if color_m else fill(color), "fontSize": D(size)}
    precision = PREC.get(measure) if precision is None else precision
    if precision is not None:
        labels["labelPrecision"] = E(int(precision))
    objs = {"labels": [P(**labels)], "categoryLabels": [P(show=E(False))]}
    return V("card", {"Values": m(measure)}, objs,
             frame(title=title, sub=sub, sub_m=sub_m, sub_color_m=sub_color_m, alt=alt or title or measure,
                   show_title=title is not None), drill=False)


def series_colors(t, col_, mapping):
    return [P(sel=sel_v(t, col_, k), fill=fill(v)) for k, v in mapping.items()]


def measure_colors(mapping):
    return [P(sel=sel_m(k), fill=fill(v)) for k, v in mapping.items()]


def axes(labels=False, legend=True, value_axis=True, end=None, scalar=False, units=None, precision=None):
    va = {"show": E(value_axis), "showAxisTitle": E(False), "gridlineShow": E(value_axis)}
    if end is not None:
        va["start"] = D(0)
        va["end"] = D(end)
    ca = {"show": E(True), "showAxisTitle": E(False)}
    if scalar:
        ca["axisType"] = E("Scalar")
    o = {"valueAxis": [P(**va)], "categoryAxis": [P(**ca)],
         "legend": [P(show=E(legend), position=E("Top"), showTitle=E(False))]}
    if labels:
        lb = {"show": E(True), "fontSize": D(8)}
        if units is not None:
            lb["labelDisplayUnits"] = D(units)
        if precision is not None:
            lb["labelPrecision"] = E(int(precision))
        o["labels"] = [P(**lb)]
    return o


def gradient3(input_measure, stops, null="asZero"):
    """Quy tắc tô màu liên tục 3 điểm (dùng cho backColor/fontColor theo measure)."""
    (v0, c0), (v1, c1), (v2, c2) = stops

    def stop(v, col_):
        s = {"color": lit(col_)}
        if v is not None:
            s["value"] = lit(float(v))
        return s
    return {"solid": {"color": {"expr": {"FillRule": {
        "Input": MS(input_measure),
        "FillRule": {"linearGradient3": {"min": stop(v0, c0), "mid": stop(v1, c1), "max": stop(v2, c2),
                                         "nullColoringStrategy": {"strategy": lit(null)}}}}}}}}


# ---------------------------------------------------------------------------
# Trang
# ---------------------------------------------------------------------------
class Page:
    def __init__(self, key, title, kind=None, w=1280, h=720, hidden=False):
        self.key, self.title, self.kind, self.w, self.h, self.hidden = key, title, kind, w, h, hidden
        self.name = hid("page", key)
        self.visuals, self.filters, self.interactions = [], [], []
        self.binding = None

    def add(self, key, x, y, w, h, visual, hidden=False, filters=None):
        name = hid(self.key, key)
        z = len(self.visuals) * 1000
        cont = {"$schema": SCH["visual"], "name": name,
                "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z},
                "visual": visual}
        if hidden:
            cont["isHidden"] = True
        if filters:
            cont["filterConfig"] = {"filters": filters}
        self.visuals.append(cont)
        return name

    def no_filter(self, source, target):
        self.interactions.append({"source": source, "target": target, "type": "NoFilter"})

    def drillthrough(self, fields):
        params = []
        for t, col_ in fields:
            fname = hid(self.key, "dt", t, col_)
            self.filters.append({"name": fname, "field": COL(t, col_), "type": "Categorical",
                                 "howCreated": "Drillthrough"})
            params.append({"name": hid(self.key, "param", t, col_), "boundFilter": fname, "fieldExpr": COL(t, col_)})
        self.binding = {"name": hid(self.key, "binding"), "type": "Drillthrough", "parameters": params}

    def json(self):
        d = {"$schema": SCH["page"], "name": self.name, "displayName": self.title,
             "displayOption": "FitToPage", "height": self.h, "width": self.w}
        if self.filters:
            d["filterConfig"] = {"filters": self.filters}
        if self.binding:
            d["pageBinding"] = self.binding
        d["objects"] = {"background": [P(color=fill(PAGE_BG), transparency=D(0))],
                        "outspace": [P(color=fill(PAGE_BG), transparency=D(0))]}
        if self.kind:
            d["type"] = self.kind
        if self.hidden:
            d["visibility"] = "HiddenInViewMode"
        if self.interactions:
            d["visualInteractions"] = self.interactions
        return d


# Bố cục: canvas 1280×720, lề 16, khoảng cách 12
X0, GAP, W = 16, 12, 1248
SLICER_Y, SLICER_H = 64, 62
BODY_Y = 136


def header(p, title, subtitle):
    p.add("title", X0, 6, 470, 58, textbox([(title, 16, True, INK), (subtitle, 9, False, INK2)]))
    nav = V("pageNavigator",
            objects={"pages": [P(showHiddenPages=E(False), showTooltipPages=E(False))],
                     "text": [P(fontSize=D(9), fontColor=fill(INK)),
                              P(sel={"id": "selected"}, fontColor=fill("#FFFFFF"))],
                     "fill": [P(fillColor=fill("#FFFFFF"), transparency=D(0)),
                              P(sel={"id": "selected"}, fillColor=fill(NAVY), transparency=D(0))],
                     "outline": [P(lineColor=fill(BORDER), roundEdge=D(6))]},
            cobj=frame(show_title=False, alt="Chuyển trang", background=False, border=False))
    p.add("nav", 494, 14, 770, 40, nav)


SLICERS = {
    "nam": (COL("Dim_Date", "Năm"), "Năm", "sync_nam"),
    "thang": (COL("Dim_Date", "Tháng"), "Tháng", "sync_thang"),
    "quan": (COL("Dim_Location", "Quận"), "Quận", "sync_quan"),
    "hang": (COL("Dim_Vendor", "Hãng"), "Hãng", "sync_hang"),
}


def slicer_row(p, keys, widths=None, extra=None, y=SLICER_Y, h=SLICER_H):
    """Hàng slicer đồng bộ giữa các trang + nút xóa bộ lọc; trả về tên visual theo key."""
    names, x = {}, X0
    items = [(k, *SLICERS[k]) for k in keys] + list(extra or [])
    for i, item in enumerate(items):
        k = item[0]
        w = (widths or {}).get(k, 150)
        if len(item) == 4:
            _, field, label, sync = item
            vis = slicer(field, label, sync=sync)
        else:
            vis = item[1]
        names[k] = p.add(f"slicer_{k}", x, y, w, h, vis)
        x += w + GAP
    names["reset"] = p.add("reset", x, y + h - 56, 120, 50,
                           button("Xóa bộ lọc", {"show": E(True), "type": E("ClearAllSlicers")}, icon="blank"))
    return names


# ---------------------------------------------------------------------------
# Các trang
# ---------------------------------------------------------------------------
def page_tong_quan(t1):
    p = Page("p1_tong_quan", "Tổng quan")
    header(p, "Tổng quan taxi vàng NYC 2024–2025",
           "Số chuyến, số khách, doanh thu; drill theo thời gian và khu vực")
    slicer_row(p, ["nam", "thang", "quan", "hang"])
    kpis = [("Số chuyến", "Số chuyến", "KPI Số chuyến"), ("Số khách", "Số khách", "KPI Số khách"),
            ("Doanh thu", "Doanh thu (USD)", "KPI Doanh thu"),
            ("DT mỗi chuyến", "Doanh thu mỗi chuyến (hợp lệ)", "KPI DT mỗi chuyến"),
            ("% tip (thẻ)", "% tip (chuyến trả thẻ)", "KPI % tip")]
    w = (W - 4 * GAP) // 5
    for i, (meas, title, kpi) in enumerate(kpis):
        p.add(f"kpi{i}", X0 + i * (w + GAP), BODY_Y, w, 92,
              card(meas, title, sub_m=kpi, sub_color_m=f"Màu {kpi}", precision=PREC.get(meas)))
    top = BODY_Y + 92 + GAP
    h = 720 - 12 - top
    line = V("lineChart", {"Category": hier(*CAL, open_to=3), "Y": m("Số chuyến", "Số khách")},
             {**axes(), "dataPoint": measure_colors({"Số chuyến": NAVY, "Số khách": ROSE}),
              "lineStyles": [P(strokeWidth=D(2)), P(sel=sel_m("Số khách"), lineStyle=E("dashed"))]},
             frame("Số chuyến và số khách theo thời gian",
                   "Drill Năm → Quý → Tháng → Ngày · chuột phải một ngày → Chi tiết ngày"))
    p.add("line", X0, top, 740, h, line)
    bar = V("clusteredBarChart", {"Category": hier(*AREA), "Y": m("Doanh thu")},
            {**axes(labels=True, legend=False, value_axis=False, units=1e6, precision=1),
             "dataPoint": [P(sel=WILD, fill=fill_m("Màu quận"))]},
            frame("Doanh thu theo quận đón → zone",
                  "Màu cố định theo quận · drill xuống zone · chuột phải zone → Chi tiết zone"),
            sort=[(MS("Doanh thu"), "Descending")])
    p.add("bar", X0 + 740 + GAP, top, W - 740 - GAP, h, bar)
    return p


def page_thoi_gian():
    p = Page("p2_thoi_gian", "Thời gian")
    header(p, "Thời gian đón và trả khách",
           "Đón theo ngày/giờ đón, trả theo ngày/giờ trả (role-playing dimension)")
    slicer_row(p, ["nam", "thang", "quan"])
    # Field parameter "Đón / Trả": heatmap đổi giữa lượt đón và lượt trả bình quân/ngày
    fp = "Đón / Trả"
    heat_ms = ["Chuyến bình quân/ngày", "Lượt trả bình quân/ngày"]
    heat = V("pivotTable", {"Rows": c("Dim_Date", "Thứ"), "Columns": c("Dim_Time", "Giờ"),
                            "Values": c(fp, fp)},
             {"values": [P(fontSize=D(8))]
              + [P(sel=dict(WILD, metadata=f"{MT}.{hm}"),
                   backColor=gradient3(hm, [(None, "#FFF7BC"), (None, "#FEC44F"), (None, "#EC7014")]))
                 for hm in heat_ms],
              "subTotals": [P(rowSubtotals=E(False), columnSubtotals=E(False))],
              "columnHeaders": [P(fontSize=D(8), columnAdjustment=E("growToFit"))],
              "rowHeaders": [P(fontSize=D(9))],
              "grid": [P(gridVertical=E(True), gridVerticalColor=fill("#FFFFFF"),
                         gridHorizontal=E(True), gridHorizontalColor=fill("#FFFFFF"))]},
             frame("Lượt đón / lượt trả bình quân mỗi ngày theo thứ × giờ",
                   "Chọn Lượt đón hoặc Lượt trả ở ô bên phải · màu càng đậm càng đông"),
             field_params={"Values": [{"parameterExpr": COL(fp, fp), "index": 0, "length": 1}]})
    p.add("heat", X0, BODY_Y, W, 292, heat)
    pick = slicer(COL(fp, fp), "Đón / Trả", mode="Basic", single=True,
                  preselect="'_Chỉ số'[Chuyến bình quân/ngày]", preselect_col=f"{fp} trường")
    pick["objects"]["general"][0]["properties"]["orientation"] = D(1)
    pick["objects"]["selection"] = [P(singleSelect=E(True), strictSingleSelect=E(True))]
    p.add("don_tra", X0 + W - 384, SLICER_Y, 384, SLICER_H, pick)
    y2 = BODY_Y + 292 + GAP
    h2 = 720 - 12 - y2
    w3 = (W - 2 * GAP) // 3
    gio = V("clusteredColumnChart", {"Category": hier(*HOURS), "Y": m("Lượt đón", "Lượt trả")},
            {**axes(), "dataPoint": measure_colors({"Lượt đón": NAVY, "Lượt trả": ROSE})},
            frame("Lượt đón và lượt trả theo khung giờ", "Drill Buổi → Giờ"))
    p.add("gio", X0, y2, w3, h2, gio)
    tuan = V("clusteredColumnChart", {"Category": hier(*WEEK, open_to=2),
                                      "Y": m("Chuyến bình quân/ngày", "Lượt trả bình quân/ngày")},
             {**axes(), "dataPoint": measure_colors({"Chuyến bình quân/ngày": NAVY,
                                                      "Lượt trả bình quân/ngày": ROSE})},
             frame("Bình quân mỗi ngày: ngày thường và cuối tuần",
                   "Drill Năm → Loại ngày → Thứ · chia số ngày để so công bằng"))
    p.add("tuan", X0 + w3 + GAP, y2, w3, h2, tuan)
    thang = V("lineChart", {"Category": c("Dim_Date", "Tháng"), "Y": m("Lượt đón", "Lượt trả")},
              {**axes(), "dataPoint": measure_colors({"Lượt đón": NAVY, "Lượt trả": ROSE}),
               "lineStyles": [P(strokeWidth=D(2)), P(sel=sel_m("Lượt trả"), lineStyle=E("dashed"))]},
              frame("Lượt đón và lượt trả theo tháng trong năm",
                    "Cộng các năm đang chọn · chọn Năm ở thanh lọc để xem riêng"))
    p.add("thang", X0 + 2 * (w3 + GAP), y2, W - 2 * (w3 + GAP), h2, thang)
    return p


def page_khu_vuc():
    p = Page("p3_khu_vuc", "Khu vực")
    header(p, "Hiệu suất theo khu vực và hãng",
           "Doanh thu tại một thời điểm (năm, tháng, ngày, giờ); top tuyến; bảng hiệu suất")
    extra = [("ngay", slicer(COL("Dim_Date", "Ngày"), "Ngày", mode="Between")),
             ("gio", slicer(COL("Dim_Time", "Giờ"), "Giờ"))]
    names = slicer_row(p, ["nam", "thang", "quan", "hang"], widths={"ngay": 230, "gio": 110},
                       extra=extra, h=74)
    top = SLICER_Y + 74 + 10
    h_routes = 290
    routes = V("barChart",
               {"Category": c("Dim_Tuyen", "Tuyến"), "Series": c("Dim_Tuyen", "Loại tuyến"), "Y": m("Số chuyến"),
                "Tooltips": m("Doanh thu", "DT mỗi chuyến", "Quãng đường TB")},
               {**axes(labels=False, legend=True, value_axis=False),
                "totals": [P(show=E(True), fontSize=D(8), labelDisplayUnits=D(1))],
                "categoryAxis": [P(show=E(True), showAxisTitle=E(False), fontSize=D(8))]},
               frame("Top 10 tuyến đông nhất (zone đón → zone trả)",
                     "Màu = loại tuyến · cuboid theo tháng: bộ lọc ngày và giờ không áp dụng"),
               sort=[(MS("Số chuyến"), "Descending")])
    r = p.add("routes", X0, top, W, h_routes, routes,
              filters=[flt_top("Dim_Tuyen", "Tuyến", 10, "Số chuyến", "top_tuyen")])
    p.no_filter(names["ngay"], r)
    p.no_filter(names["gio"], r)
    # Hàng dưới: hai bảng chia đều (618 + 12 + 618 = W)
    y3 = top + h_routes + GAP
    h3 = 720 - 12 - y3
    WH = (W - GAP) // 2
    XR = X0 + WH + GAP
    rev = V("pivotTable",
            {"Rows": matrix_rows(*AREA), "Columns": c("Dim_Vendor", "Hãng"), "Values": m("Doanh thu")},
            {"columnHeaders": [P(wordWrap=E(True), autoExpand=E(True), columnAdjustment=E("growToFit"))]},
            frame("Doanh thu theo quận đón → zone, tách theo hãng",
                  "Bấm + ở quận để xem zone · Myle và Helix gộp vào nhóm Khác"),
            sort=[(MS("Doanh thu"), "Descending")], expansion=collapsed(AREA))
    p.add("bar", X0, y3, WH, h3, rev)
    table = V("tableEx",
              {"Values": c("Phân tích theo", "Phân tích theo")
               + m("Doanh thu", "Số chuyến", "DT mỗi chuyến", "Quãng đường TB", "Tốc độ TB")},
              {"values": [P(fontSize=D(9))], "columnHeaders": [P(fontSize=D(9), wordWrap=E(True))]},
              frame("Bảng hiệu suất", "Đổi chiều phân tích ở ô bên phải (pivot)"),
              sort=[(MS("Doanh thu"), "Descending")],
              field_params={"Values": [{"parameterExpr": COL("Phân tích theo", "Phân tích theo"),
                                        "index": 0, "length": 1}]})
    p.add("table", XR, y3, WH, h3, table)
    p.add("pivot_slicer", XR + WH - 230, y3 + 4, 222, 54,
          slicer(COL("Phân tích theo", "Phân tích theo"), "Phân tích theo", single=True,
                 preselect="'Dim_Location'[Quận]", preselect_col="Phân tích theo trường"))
    return p


def page_thanh_toan():
    p = Page("p4_thanh_toan", "Thanh toán")
    header(p, "Thanh toán và hồ sơ chuyến",
           "Thanh toán × quận × tháng; khách × loại giá × quãng đường")
    slicer_row(p, ["nam", "thang", "quan", "hang"])
    hl, hr = 300, 720 - 12 - (BODY_Y + 300 + GAP)
    y2 = BODY_Y + 300 + GAP
    WH = (W - GAP) // 2          # hai cột bằng nhau: 618 + 12 + 618
    XR = X0 + WH + GAP
    # CB3: số chuyến tuyệt đối theo quận × hình thức thanh toán (matrix vì Manhattan lớn gấp nhiều lần)
    stack = V("pivotTable",
              {"Rows": matrix_rows(*AREA), "Columns": c("Dim_PaymentType", "Nhóm thanh toán"),
               "Values": m("Số chuyến")},
              {"values": [P(sel=dict(WILD, metadata=f"{MT}.Số chuyến"),
                            backColor={"solid": {"color": {"expr": {"FillRule": {
                                "Input": MS("% số chuyến"),
                                "FillRule": {"linearGradient2": {
                                    "min": {"color": lit("#FFFFFF")}, "max": {"color": lit("#FE9929")},
                                    "nullColoringStrategy": {"strategy": lit("asZero")}}}}}}}})],
               "columnHeaders": [P(columnAdjustment=E("growToFit"), titleAlignment=E("Left"),
                                   alignment=E("Left"))],
               "rowHeaders": [P(wordWrap=E(True), alignment=E("Left"), autoExpand=E(True))]},
              frame("Số chuyến theo hình thức thanh toán và quận đón",
                    "Bấm + ở quận để xem zone · bấm một quận để lọc xu hướng theo tháng"),
              sort=[(MS("Số chuyến"), "Descending")], expansion=collapsed(AREA))
    p.add("stack", X0, BODY_Y, WH, hl, stack)
    trend = V("lineChart",
              {"Category": hier(*CAL, open_to=3), "Series": c("Dim_PaymentType", "Nhóm thanh toán"),
               "Y": m("% số chuyến")},
              {**axes(), "dataPoint": series_colors("Dim_PaymentType", "Nhóm thanh toán", PAYMENT),
               "lineStyles": [P(strokeWidth=D(2))]},
              frame("Tỷ trọng hình thức thanh toán theo tháng", "% trên tổng số chuyến của tháng"))
    p.add("trend", X0, y2, WH, hr, trend)
    # CB5: loại giá → dải quãng đường (dòng) × nhóm khách (cột)
    rate_band = ["Dim_RateCode.Loại giá", "Dim_TripProfile.Dải quãng đường"]
    matrix = V("pivotTable",
               {"Rows": c("Dim_RateCode", "Loại giá") + c("Dim_TripProfile", "Dải quãng đường"),
                "Columns": c("Dim_TripProfile", "Nhóm khách"), "Values": m("Số chuyến")},
               {"values": [P(fontSize=D(8)),
                           P(sel=dict(WILD, metadata=f"{MT}.Số chuyến"),
                             backColor=gradient3("% trong loại giá",
                                                 [(0, "#FFFFFF"), (0.25, "#FED98E"), (0.5, "#FE9929")]))],
                "columnHeaders": [P(columnAdjustment=E("growToFit"), defaultColumnWidth=D(90),
                                    autoExpand=E(True))],
                "rowHeaders": [P(fontSize=D(9), autoExpand=E(True), wordWrap=E(True), alignment=E("Left"))],
                "columnWidth": [P(sel={"metadata": f"{MT}.Số chuyến"}, value=D(68)),
                                P(sel={"data": [{"total": [COL("Dim_TripProfile", "Dải quãng đường")]}]},
                                  value=D(147)),
                                P(sel={"metadata": "Dim_RateCode.Loại giá"}, value=D(152))],
                "grid": [P(rowPadding=D(2))], "general": [P(layout=E("Compact"))]},
               frame("Số chuyến: loại giá → dải quãng đường × nhóm khách",
                     "Nền = tỷ trọng trong loại giá · bấm + ở loại giá để xem dải quãng đường"),
               sort=[(COL("Dim_RateCode", "Loại giá"), "Ascending")],
               expansion=[{"roles": ["Rows"], "root": {},
                           "levels": [{"queryRefs": [rate_band[0]], "isCollapsed": True,
                                       "identityKeys": [COL("Dim_RateCode", "Loại giá")], "isPinned": True},
                                      {"queryRefs": [rate_band[1]], "isCollapsed": True, "isPinned": True}]}])
    p.add("matrix", XR, BODY_Y, WH, hl, matrix)
    w2 = (WH - GAP) // 2
    sort_rate = [(COL("Dim_RateCode", "Loại giá"), "Ascending")]
    tip = V("clusteredBarChart",
            {"Category": c("Dim_RateCode", "Loại giá"), "Y": m("% tip (thẻ)"), "Tooltips": m("Số chuyến thẻ")},
            {**axes(labels=True, legend=False, value_axis=False),
             "categoryAxis": [P(show=E(True), showAxisTitle=E(False), maxMarginFactor=E(50))]},
            frame("% tip theo loại giá"),
            sort=sort_rate)
    # Bỏ "Đi nhóm" (chỉ vài chuyến, % tip nhiễu) và "Null/không xác định" khỏi hai biểu đồ so sánh
    rates = ["Giá tiêu chuẩn", "JFK", "Newark", "Nassau hoặc Westchester", "Giá thỏa thuận"]
    p.add("tip", XR, y2, w2, hr, tip, filters=[flt_in("Dim_RateCode", "Loại giá", rates, "tip_rates")])
    speed = V("clusteredBarChart",
              {"Category": c("Dim_RateCode", "Loại giá"), "Y": m("Tốc độ TB"), "Tooltips": m("Số chuyến")},
              {**axes(labels=True, legend=False, value_axis=False),
               "dataPoint": [P(sel=WILD, fill=fill_m("Màu tốc độ theo cỡ mẫu"))]},
              frame("Tốc độ trung bình theo loại giá"), sort=sort_rate)
    p.add("speed", XR + w2 + GAP, y2, WH - w2 - GAP, hr, speed,
          filters=[flt_in("Dim_RateCode", "Loại giá", rates, "speed_rates")])
    return p


def page_tang_truong(t2):
    p = Page("p5_tang_truong", "Tăng trưởng")
    header(p, "Tăng trưởng doanh thu và số chuyến",
           "So với tháng trước (MoM) và cùng kỳ năm trước (YoY)")
    slicer_row(p, ["nam", "thang", "quan", "hang"])
    kpis = [("Doanh thu", "Doanh thu (USD)", "KPI Doanh thu"), ("Số chuyến", "Số chuyến", "KPI Số chuyến"),
            ("DT mỗi chuyến", "Doanh thu mỗi chuyến", "KPI DT mỗi chuyến"), ("Số khách", "Số khách", "KPI Số khách"),
            ("% tip (thẻ)", "% tip (chuyến trả thẻ)", "KPI % tip")]
    w = (W - 4 * GAP) // 5
    for i, (meas, title, kpi) in enumerate(kpis):
        p.add(f"kpi{i}", X0 + i * (w + GAP), BODY_Y, w, 88,
              card(meas, title, sub_m=kpi, sub_color_m=f"Màu {kpi}", precision=PREC.get(meas)))
    y1 = BODY_Y + 88 + GAP
    h1 = 232
    y2 = y1 + h1 + GAP
    h2 = 720 - 12 - y2
    yoy_line = V("lineChart",
                 {"Category": c("Dim_Date", "Tháng"), "Series": c("Dim_Date", "Năm"), "Y": m("Doanh thu")},
                 {**axes(), "dataPoint": series_colors("Dim_Date", "Năm", YEAR),
                  "lineStyles": [P(strokeWidth=D(2)), P(sel=sel_v("Dim_Date", "Năm", 2025), strokeWidth=D(3))]},
                 frame("Doanh thu theo tháng: 2025 so với 2024",
                       "Xám = năm trước, xanh đậm = năm nay", tooltip=t2))
    p.add("yoy_line", X0, y1, 616, h1, yoy_line)
    mom = V("clusteredColumnChart", {"Category": hier(*CAL, open_to=3), "Y": m("Δ% Doanh thu MoM")},
            {**axes(legend=False), "dataPoint": [P(sel=WILD, fill=fill_m("Màu Δ% DT MoM"))]},
            frame("Δ% doanh thu so với tháng trước (MoM)", "Xanh = tăng, đỏ = giảm"))
    p.add("mom", X0, y2, 616, h2, mom)
    yoy = V("clusteredColumnChart", {"Category": c("Dim_Date", "Tháng"), "Y": m("Δ% Doanh thu YoY")},
            {**axes(legend=False), "dataPoint": [P(sel=WILD, fill=fill_m("Màu Δ% DT YoY"))]},
            frame("Δ% doanh thu so với cùng kỳ năm trước (YoY)", "Các tháng 2025 so với 2024"))
    p.add("yoy", X0 + 616 + GAP, y1, 620, h1, yoy, filters=[flt_in("Dim_Date", "Năm", [2025], "yoy_2025")])
    cols = {"Doanh thu": "Doanh thu", "Δ% Doanh thu MoM": "Δ% DT MoM", "Δ% Doanh thu YoY": "Δ% DT YoY",
            "Δ% Số chuyến MoM": "Δ% chuyến MoM", "Δ% Số chuyến YoY": "Δ% chuyến YoY",
            "Cảnh báo tăng trưởng": "Cảnh báo"}
    colors = {"Δ% Doanh thu MoM": "Màu Δ% DT MoM", "Δ% Doanh thu YoY": "Màu Δ% DT YoY",
              "Δ% Số chuyến MoM": "Màu Δ% chuyến MoM", "Δ% Số chuyến YoY": "Màu Δ% chuyến YoY"}
    table = V("tableEx", {"Values": c("Dim_Date", "Năm-Tháng", name="Tháng")
                          + [proj(MS(k), name=v) for k, v in cols.items()]},
              {"values": [P(fontSize=D(8))]
               + [P(sel=dict(WILD, metadata=f"{MT}.{k}"), fontColor=fill_m(v)) for k, v in colors.items()]
               + [P(sel=dict(WILD, metadata=f"{MT}.Cảnh báo tăng trưởng"), fontColor=fill(BAD))],
               "columnHeaders": [P(fontSize=D(8), wordWrap=E(True))]},
              frame("Bảng tăng trưởng theo tháng", "Cảnh báo khi doanh thu giảm hơn 10%"),
              sort=[(COL("Dim_Date", "Năm-Tháng"), "Ascending")])
    p.add("table", X0 + 616 + GAP, y2, 620, h2, table)
    return p


def page_nguyen_nhan():
    p = Page("p6_nguyen_nhan", "Nhân tố DT")
    header(p, "Nguyên nhân thay đổi doanh thu",
           "Cầu doanh thu: số chuyến, cơ cấu chuyến, giá mỗi chuyến, chuyến bất thường")
    extra = [("ky_goc", slicer(COL("Kỳ gốc", "Kỳ gốc"), "Kỳ gốc", single=True, preselect="2024-05")),
             ("ky_ss", slicer(COL("Kỳ so sánh", "Kỳ so sánh"), "Kỳ so sánh", single=True, preselect="2024-06"))]
    slicer_row(p, ["quan", "hang"], extra=extra)
    kpis = [card("DT kỳ gốc", "Doanh thu kỳ gốc", sub_m="Tên kỳ gốc"),
            card("DT kỳ so sánh", "Doanh thu kỳ so sánh", sub_m="Tên kỳ so sánh"),
            card("Δ DT hai kỳ", "Chênh lệch doanh thu", sub="Kỳ so sánh − kỳ gốc", color_m="Màu Δ hai kỳ"),
            card("Δ% chuyến hai kỳ", "Δ% số chuyến", sub="Thay đổi khối lượng", color_m="Màu Δ% chuyến hai kỳ"),
            card("Δ% DT mỗi chuyến hai kỳ", "Δ% doanh thu mỗi chuyến", sub="Thay đổi giá trị một chuyến",
                 color_m="Màu Δ% DT mỗi chuyến hai kỳ")]
    w = (W - 4 * GAP) // 5
    for i, k in enumerate(kpis):
        p.add(f"kpi{i}", X0 + i * (w + GAP), BODY_Y, w, 92, k)
    y1 = BODY_Y + 92 + GAP
    wf_y = y1 + 44
    wf_h = 720 - 12 - wf_y
    sentiment = {"sentimentColors": [P(increaseFill=fill(GOOD), decreaseFill=fill(BAD), totalFill=fill(INK2))],
                 **axes(labels=True, legend=False, units=1e6, precision=2)}
    sentiment1 = {**sentiment, "labels": [P(**sentiment["labels"][0]["properties"], labelPosition=E("Auto"))]}
    wf1 = V("waterfallChart", {"Category": c("Cầu doanh thu", "Bước"), "Y": m("Cầu doanh thu")}, sentiment1,
            frame(title_m="Kết luận hai kỳ",
                  sub="Các hiệu ứng cộng lại = chênh lệch doanh thu (cột Total) · xanh tăng, đỏ giảm",
                  alt="Waterfall cầu doanh thu theo hiệu ứng số chuyến, cơ cấu, giá mỗi chuyến"),
            sort=[(COL("Cầu doanh thu", "Bước"), "Ascending")])
    wf2 = V("waterfallChart", {"Category": c("Thành phần phí", "Thành phần"), "Y": m("Cầu theo thành phần phí")},
            sentiment,
            frame("Chênh lệch doanh thu theo khoản phí",
                  "Δ từng khoản phí cộng lại = chênh lệch doanh thu (cột Total) · phí vùng CBD từ 01/2025"),
            sort=[(COL("Thành phần phí", "Thành phần"), "Ascending")])
    steps = ["Hiệu ứng số chuyến", "Hiệu ứng cơ cấu chuyến", "Hiệu ứng giá mỗi chuyến",
             "Chuyến bất thường (âm/outlier)"]
    comps = ["Cước (fare)", "Phụ phí giờ cao điểm/đêm", "Thuế MTA", "Tiền tip", "Phí cầu đường",
             "Phụ phí cải thiện", "Phụ phí tắc nghẽn NY", "Phí sân bay", "Phí vùng CBD (từ 01/2025)",
             "Chênh lệch khác"]
    n_wf1 = p.add("wf_pvm", X0, wf_y, 616, wf_h, wf1,
                  filters=[flt_in("Cầu doanh thu", "Bước", steps, "wf_steps")])
    n_wf2 = p.add("wf_phi", X0, wf_y, 616, wf_h, wf2, hidden=True,
                  filters=[flt_in("Thành phần phí", "Thành phần", comps, "wf_comps")])
    tree = V("decompositionTreeVisual",
             {"Analyze": m("Δ DT hai kỳ"),
              "ExplainBy": c("Dim_Location", "Quận") + c("Dim_Vendor", "Hãng")
              + c("Dim_PaymentType", "Nhóm thanh toán") + c("Dim_RateCode", "Loại giá")
              + c("Dim_TripProfile", "Dải quãng đường")},
             None,
             cobj=frame("Chênh lệch doanh thu nằm ở đâu?",
                        "Bấm + để tách theo quận, hãng, thanh toán, loại giá, dải quãng đường"))
    n_tree = p.add("tree", X0, wf_y, 616, wf_h, tree, hidden=True)
    types = {n_tree: "decompositionTreeVisual"}
    bms = [bookmark("pvm", "Cầu theo hiệu ứng", p, show=[n_wf1], hide=[n_wf2, n_tree], types=types),
           bookmark("phi", "Cầu theo khoản phí", p, show=[n_wf2], hide=[n_wf1, n_tree], types=types),
           bookmark("tree", "Tách theo chiều", p, show=[n_tree], hide=[n_wf1, n_wf2], types=types)]
    labels = ["Theo hiệu ứng (PVM)", "Theo khoản phí", "Tách theo chiều"]
    bw = (616 - 2 * GAP) // 3
    for i, (bm, label) in enumerate(zip(bms, labels)):
        p.add(f"btn_{i}", X0 + i * (bw + GAP), y1, bw, 40,
              button(label, {"show": E(True), "type": E("Bookmark"), "bookmark": E(bm["name"])},
                     primary=i == 0))
    per_trip = V("clusteredBarChart",
                 {"Category": c("Thành phần phí", "Thành phần"), "Y": m("Δ mỗi chuyến theo thành phần")},
                 {**axes(labels=True, legend=False, value_axis=True),
                  "categoryAxis": [P(show=E(True), showAxisTitle=E(False), fontSize=D(9))],
                  "dataPoint": [P(sel=WILD, fill=fill_m("Màu Δ mỗi chuyến"))]},
                 frame("Doanh thu mỗi chuyến thay đổi ở khoản phí nào?",
                       "Chênh lệch USD/chuyến (chuyến hợp lệ) giữa kỳ so sánh và kỳ gốc · xanh = tăng, đỏ = giảm"
                       " · các dòng cộng lại = Δ doanh thu mỗi chuyến"),
                 sort=[(MS("Δ mỗi chuyến theo thành phần"), "Ascending")])
    p.add("per_trip", X0 + 616 + GAP, y1, 620, 720 - 12 - y1, per_trip,
          filters=[flt_in("Thành phần phí", "Thành phần", comps, "per_trip_comps")])
    return p, bms


def shape_map(value_measure, tooltip_measures, title, sub, tooltip_page):
    objs = {
        "shape": [P(map={"geoJson": {
            "type": E("packaged"), "name": E(MAP_FILE),
            "content": {"expr": {"ResourcePackageItem": {"PackageName": "RegisteredResources", "PackageType": 1,
                                                         "ItemName": MAP_FILE}}}}},
            projectionEnum=E("mercator"))],
        "dataPoint": [P(fillRule={"linearGradient3": {
            "min": {"color": E(YLORBR[0]), "value": D(1)},
            "mid": {"color": E(YLORBR[2]), "value": D(3)},
            "max": {"color": E(YLORBR[4]), "value": D(5)},
            "nullColoringStrategy": {"strategy": E("noColor")}}})],
        "defaultColors": [P(defaultColor=fill("#E1DFDD"), borderColor=fill("#FFFFFF"))],
        "legend": [P(show=E(False))],
    }
    return V("shapeMap", {"Category": c("Dim_Location", "Mã bản đồ"), "Value": m(value_measure),
                          "Tooltips": m(*tooltip_measures)},
             objs, frame(title, sub, tooltip=tooltip_page))


def page_ban_do(t1):
    p = Page("p7_ban_do", "Bản đồ")
    header(p, "Bản đồ mật độ và xu hướng",
           "Mật độ đón/trả theo zone; doanh thu quận × tháng; xu hướng theo giờ")
    slicer_row(p, ["nam", "thang", "quan"])
    hmap = 296
    wm = 380
    n1 = p.add("map_don", X0, BODY_Y, wm, hmap,
               shape_map("Lớp mật độ đón", ["Mật độ đón", "Lượt đón"], "Mật độ đón khách",
                         "Chuyến/km²/ngày, 5 lớp phân vị: càng đậm càng dày", t1))
    n2 = p.add("map_tra", X0 + wm + GAP, BODY_Y, wm, hmap,
               shape_map("Lớp mật độ trả", ["Mật độ trả", "Lượt trả"], "Mật độ trả khách",
                         "Chuyến/km²/ngày, 5 lớp phân vị: càng đậm càng dày", t1))
    p.no_filter(n1, n2)
    p.no_filter(n2, n1)
    x3 = X0 + 2 * (wm + GAP)
    w3 = W - 2 * (wm + GAP)
    p.add("metric", x3, BODY_Y, w3, 65,
          slicer(COL("Chọn chỉ số", "Chọn chỉ số"), "Chỉ số", single=True,
                 preselect="'_Chỉ số'[% chuyến trong ngày]", preselect_col="Chọn chỉ số trường"))
    trend = V("lineChart",
              {"Category": c("Dim_Time", "Hour_24", name="Giờ"), "Series": c("Dim_Location", "Quận"),
               "Y": c("Chọn chỉ số", "Chọn chỉ số")},
              {**axes(scalar=True), "dataPoint": series_colors("Dim_Location", "Quận", BOROUGH),
               "lineStyles": [P(strokeWidth=D(2))]},
              frame("Xu hướng theo giờ trong ngày, mỗi quận một đường",
                    "Đổi chỉ số ở ô bên trên · tỷ trọng giúp so hình dạng giữa các quận"),
              field_params={"Y": [{"parameterExpr": COL("Chọn chỉ số", "Chọn chỉ số"), "index": 0, "length": 1}]})
    p.add("trend", x3, BODY_Y + 76, w3, hmap - 76, trend)
    y2 = BODY_Y + hmap + GAP
    matrix = V("pivotTable",
               {"Rows": hier(*AREA), "Columns": c("Dim_Date", "Tháng"), "Values": m("Doanh thu (triệu USD)")},
               {"values": [P(fontSize=D(9)),
                           P(sel=dict(WILD, metadata=f"{MT}.Doanh thu (triệu USD)"),
                             backColor=gradient3("Chỉ số DT so với TB tháng của quận",
                                                 [(0.85, "#EF8A62"), (1.0, "#F7F7F7"), (1.15, "#67A9CF")]))],
                "columnHeaders": [P(fontSize=D(9))], "rowHeaders": [P(fontSize=D(9))],
                "grid": [P(rowPadding=D(1))],
                "columnWidth": [P(sel={"metadata": f"{MT}.Doanh thu (triệu USD)"}, value=D(84))],
                "subTotals": [P(columnSubtotals=E(False))]},
               frame("Doanh thu theo quận × 12 tháng (triệu USD)",
                     "Cộng các năm đang chọn · nền xanh = cao hơn tháng trung bình của chính quận, đỏ = thấp hơn"
                     " · bấm + để xem zone"))
    p.add("matrix", X0, y2, W, 720 - 12 - y2, matrix)
    return p


def page_chi_tiet_zone():
    p = Page("d1_zone", "Chi tiết zone", kind="Drillthrough", hidden=True)
    p.drillthrough([("Dim_Location", "Tên zone"), ("Dim_Location", "Mã bản đồ")])
    p.add("back", X0, 14, 120, 40, button("← Quay lại", {"show": E(True), "type": E("Back")}))
    p.add("title", 150, 8, 900, 48, card("Tiêu đề zone", None, size=16,
                                         alt="Tên zone đang xem chi tiết"))
    kpis = [("Lượt đón", "Lượt đón"), ("Lượt trả", "Lượt trả"), ("Doanh thu", "Doanh thu (USD, theo nơi đón)"),
            ("DT mỗi chuyến", "Doanh thu mỗi chuyến"), ("Mật độ đón", "Mật độ đón (chuyến/km²/ngày)")]
    w = (W - 4 * GAP) // 5
    for i, (meas, title) in enumerate(kpis):
        p.add(f"kpi{i}", X0 + i * (w + GAP), 64, w, 80, card(meas, title, size=20))
    y1, h1 = 156, 236
    monthly = V("lineChart", {"Category": hier(*CAL, open_to=3), "Y": m("Lượt đón", "Lượt trả")},
                {**axes(), "dataPoint": measure_colors({"Lượt đón": NAVY, "Lượt trả": ROSE}),
                 "lineStyles": [P(strokeWidth=D(2)), P(sel=sel_m("Lượt trả"), lineStyle=E("dashed"))]},
                frame("Lượt đón và lượt trả theo tháng"))
    p.add("monthly", X0, y1, 616, h1, monthly)
    hourly = V("clusteredColumnChart", {"Category": c("Dim_Time", "Giờ"), "Y": m("Lượt đón", "Lượt trả")},
               {**axes(), "dataPoint": measure_colors({"Lượt đón": NAVY, "Lượt trả": ROSE})},
               frame("Hồ sơ theo giờ trong ngày", "Giờ cao điểm đón và trả của zone"))
    p.add("hourly", X0 + 616 + GAP, y1, 620, h1, hourly)
    y2 = y1 + h1 + GAP
    h2 = 720 - 12 - y2
    dest = V("clusteredBarChart", {"Category": c("Dim_Tuyen", "Zone trả"), "Y": m("Số chuyến"),
                                   "Tooltips": m("Doanh thu", "Quãng đường TB")},
             {**axes(labels=True, legend=False, value_axis=False),
              "categoryAxis": [P(show=E(True), showAxisTitle=E(False), fontSize=D(8))],
              "dataPoint": [P(fill=fill(NAVY))]},
             frame("10 điểm đến phổ biến của khách đón tại zone này", "Tổng hợp theo tháng (cuboid tuyến)"),
             sort=[(MS("Số chuyến"), "Descending")])
    p.add("dest", X0, y2, 616, h2, dest, filters=[flt_top("Dim_Tuyen", "Zone trả", 10, "Số chuyến", "top_dest")])
    pay = V("clusteredBarChart", {"Category": c("Dim_PaymentType", "Nhóm thanh toán"), "Y": m("% số chuyến")},
            {**axes(labels=True, legend=False),
             "dataPoint": series_colors("Dim_PaymentType", "Nhóm thanh toán", PAYMENT)},
            frame("Cơ cấu hình thức thanh toán"), sort=[(COL("Dim_PaymentType", "Nhóm thanh toán"), "Ascending")])
    p.add("pay", X0 + 616 + GAP, y2, 620, h2, pay)
    return p


def page_chi_tiet_ngay():
    p = Page("d2_ngay", "Chi tiết ngày", kind="Drillthrough", hidden=True)
    p.drillthrough([("Dim_Date", "Ngày")])
    p.add("back", X0, 14, 120, 40, button("← Quay lại", {"show": E(True), "type": E("Back")}))
    p.add("title", 150, 8, 900, 48, card("Tiêu đề ngày", None, size=16, alt="Ngày đang xem chi tiết"))
    kpis = [("Số chuyến", "Số chuyến"), ("Doanh thu", "Doanh thu (USD)"), ("DT mỗi chuyến", "Doanh thu mỗi chuyến"),
            ("Lượt đón TB cùng thứ", "Bình quân các ngày cùng thứ trong năm")]
    w = (W - 3 * GAP) // 4
    for i, (meas, title) in enumerate(kpis):
        p.add(f"kpi{i}", X0 + i * (w + GAP), 64, w, 80, card(meas, title, size=20))
    y1 = 156
    h1 = 720 - 12 - y1
    hourly = V("lineChart", {"Category": c("Dim_Time", "Giờ"),
                             "Y": m("Lượt đón", "Lượt đón TB cùng thứ", "Lượt trả")},
               {**axes(), "dataPoint": measure_colors({"Lượt đón": NAVY, "Lượt đón TB cùng thứ": PY_GREY,
                                                       "Lượt trả": ROSE}),
                "lineStyles": [P(strokeWidth=D(2)), P(sel=sel_m("Lượt đón TB cùng thứ"), lineStyle=E("dashed")),
                               P(sel=sel_m("Lượt trả"), lineStyle=E("dotted"))]},
               frame("Lượt đón, lượt trả theo giờ so với ngày bình thường cùng thứ",
                     "Xám đứt nét = bình quân các ngày cùng thứ trong năm"))
    p.add("hourly", X0, y1, 760, h1, hourly)
    bar = V("clusteredBarChart", {"Category": c("Dim_Location", "Quận"), "Y": m("Doanh thu")},
            {**axes(labels=True, legend=False), "dataPoint": [P(sel=WILD, fill=fill_m("Màu quận"))]},
            frame("Doanh thu trong ngày theo quận đón"), sort=[(MS("Doanh thu"), "Descending")])
    p.add("bar", X0 + 760 + GAP, y1, W - 760 - GAP, h1, bar)
    return p


def page_tooltip_zone():
    p = Page("t1_zone", "Tooltip zone", kind="Tooltip", w=320, h=240, hidden=True)
    p.binding = {"name": hid(p.key, "binding"), "type": "Tooltip"}
    p.add("title", 0, 0, 320, 44, card("Tiêu đề zone", None, size=11))
    p.add("k1", 0, 44, 160, 70, card("Lượt đón", "Lượt đón", size=16))
    p.add("k2", 160, 44, 160, 70, card("Mật độ đón", "Chuyến/km²/ngày", size=16))
    spark = V("lineChart", {"Category": c("Dim_Date", "Đầu tháng"), "Y": m("Lượt đón", "Lượt trả")},
              {**axes(legend=False), "valueAxis": [P(show=E(False), gridlineShow=E(False))],
               "categoryAxis": [P(show=E(False), axisType=E("Scalar"))],
               "dataPoint": measure_colors({"Lượt đón": NAVY, "Lượt trả": ROSE})},
              frame("Lượt đón (xanh) và trả (hồng) theo tháng"))
    p.add("spark", 0, 114, 320, 126, spark)
    return p


def page_tooltip_thang():
    p = Page("t2_thang", "Tooltip tháng", kind="Tooltip", w=320, h=240, hidden=True)
    p.binding = {"name": hid(p.key, "binding"), "type": "Tooltip"}
    items = [("Doanh thu", "Doanh thu"), ("Số chuyến", "Số chuyến"), ("DT mỗi chuyến", "DT mỗi chuyến"),
             ("% tip (thẻ)", "% tip (thẻ)")]
    for i, (meas, title) in enumerate(items):
        p.add(f"k{i}", (i % 2) * 160, (i // 2) * 120, 160, 120, card(meas, title, size=16))
    return p


# ---------------------------------------------------------------------------
# Bookmark, theme, report
# ---------------------------------------------------------------------------
def bookmark(key, display, page, show, hide, types=None):
    types = types or {}
    vcs = {v: {"singleVisual": {"visualType": types.get(v, "waterfallChart"), "objects": {}}} for v in show}
    vcs.update({v: {"singleVisual": {"visualType": types.get(v, "waterfallChart"), "objects": {},
                                     "display": {"mode": "hidden"}}} for v in hide})
    return {"$schema": SCH["bookmark"], "displayName": display, "name": hid("bookmark", key),
            "options": {"targetVisualNames": show + hide, "applyOnlyToTargetVisuals": True, "suppressData": True},
            "explorationState": {"version": "1.3", "activeSection": page.name,
                                 "sections": {page.name: {"visualContainers": vcs}}}}


def solid(hexc):
    return {"solid": {"color": hexc}}


THEME = {
    "name": "NYC Taxi BI",
    "dataColors": [NAVY, ROSE, "#DDAA33", "#44AA99", "#332288", "#AA4499", "#999933", "#88CCEE"],
    "foreground": INK, "foregroundNeutralSecondary": INK2, "foregroundNeutralTertiary": PY_GREY,
    "background": "#FFFFFF", "backgroundLight": PAGE_BG, "backgroundNeutral": "#C8C6C4",
    "tableAccent": NAVY, "good": GOOD, "neutral": "#F7F7F7", "bad": BAD,
    "maximum": YLORBR[4], "center": YLORBR[2], "minimum": YLORBR[0],
    "textClasses": {
        "callout": {"fontSize": 22, "fontFace": "Segoe UI Semibold", "color": INK},
        "title": {"fontSize": 12, "fontFace": "Segoe UI Semibold", "color": INK},
        "header": {"fontSize": 11, "fontFace": "Segoe UI Semibold", "color": INK},
        "label": {"fontSize": 9, "fontFace": "Segoe UI", "color": INK2},
    },
    "visualStyles": {
        "*": {"*": {
            "title": [{"show": True, "fontColor": solid(INK), "fontSize": 11, "titleWrap": True}],
            "subTitle": [{"fontColor": solid(INK2), "fontSize": 9, "titleWrap": True}],
            "background": [{"show": True, "color": solid("#FFFFFF"), "transparency": 0}],
            "border": [{"show": True, "color": solid(BORDER), "radius": 6, "width": 1}],
            "dropShadow": [{"show": False}],
            "padding": [{"top": 6, "bottom": 6, "left": 10, "right": 10}],
            "valueAxis": [{"gridlineColor": solid(GRID), "gridlineStyle": "dotted", "labelColor": solid(INK2),
                           "fontSize": 9}],
            "categoryAxis": [{"labelColor": solid(INK2), "fontSize": 9}],
            "legend": [{"labelColor": solid(INK2), "fontSize": 9}],
            "labels": [{"color": solid(INK2), "fontSize": 8}],
        }},
        "page": {"*": {"background": [{"color": solid(PAGE_BG), "transparency": 0}],
                       "outspace": [{"color": solid(PAGE_BG), "transparency": 0}]}},
        "lineChart": {"*": {"lineStyles": [{"lineChartType": "linear", "showMarker": False}]}},
        "textbox": {"*": {"background": [{"show": False}], "border": [{"show": False}]}},
        "actionButton": {"*": {"background": [{"show": False}], "border": [{"show": False}]}},
        "pageNavigator": {"*": {"background": [{"show": False}], "border": [{"show": False}]}},
    },
}


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    shutil.rmtree(DEF, ignore_errors=True)
    static = RPT / "StaticResources"
    shutil.rmtree(static, ignore_errors=True)
    (static / "SharedResources" / "BaseThemes").mkdir(parents=True)
    (static / "RegisteredResources").mkdir(parents=True)
    shutil.copy(DESKTOP_THEMES / f"{BASE_THEME}.json", static / "SharedResources" / "BaseThemes")
    write(static / "RegisteredResources" / THEME_FILE, THEME)
    shutil.copy(OLAP / MAP_FILE, static / "RegisteredResources" / MAP_FILE)

    t1, t2 = page_tooltip_zone(), page_tooltip_thang()
    p6, bookmarks = page_nguyen_nhan()
    pages = [page_tong_quan(t1.name), page_thoi_gian(), page_khu_vuc(), page_thanh_toan(),
             page_tang_truong(t2.name), p6, page_ban_do(t1.name),
             page_chi_tiet_zone(), page_chi_tiet_ngay(), t1, t2]

    write(RPT / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, "nyc-taxi-dashboard/report"))}})
    write(RPT / "definition.pbir", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0",
        "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    write(DEF / "version.json", {"$schema": SCH["version"], "version": "2.0.0"})
    write(DEF / "report.json", {
        "$schema": SCH["report"],
        "themeCollection": {
            "baseTheme": {"name": BASE_THEME, "reportVersionAtImport": THEME_VERSION, "type": "SharedResources"},
            "customTheme": {"name": THEME_FILE, "reportVersionAtImport": THEME_VERSION,
                            "type": "RegisteredResources"}},
        "filterConfig": {"filters": [flt_in("Dim_Date", "Năm", [2024, 2025], "report_nam")]},
        "objects": {"outspacePane": [P(expanded=E(False))]},
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": THEME_FILE, "path": THEME_FILE, "type": "CustomTheme"},
                       {"name": MAP_FILE, "path": MAP_FILE, "type": "ShapeMap"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                     "allowChangeFilterTypes": True, "useEnhancedTooltips": True,
                     "useDefaultAggregateDisplayName": True, "exportDataMode": "AllowSummarized"}})
    write(DEF / "pages" / "pages.json", {"$schema": SCH["pages"], "pageOrder": [p.name for p in pages],
                                         "activePageName": pages[0].name})
    n_vis = 0
    for p in pages:
        write(DEF / "pages" / p.name / "page.json", p.json())
        for v in p.visuals:
            write(DEF / "pages" / p.name / "visuals" / v["name"] / "visual.json", v)
            n_vis += 1
    write(DEF / "bookmarks" / "bookmarks.json",
          {"$schema": SCH["bookmarks"], "items": [{"name": b["name"]} for b in bookmarks]})
    for b in bookmarks:
        write(DEF / "bookmarks" / f"{b['name']}.bookmark.json", b)
    write(DASH / f"{NAME}.pbip", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}})
    print(f"Report: {RPT}")
    print(f"  {len(pages)} trang, {n_vis} visual, {len(bookmarks)} bookmark")


if __name__ == "__main__":
    main()
