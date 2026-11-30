from lab_project_bi.utils.etl import attach_dds, connect, flow_run, run_id_of

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

FLOW = "stage_to_dds_dim"

# SCD1: ghi đè thuộc tính zone theo stage; dòng -1 (seed) giữ nguyên.
# D5: Borough và Service_Zone 'N/A' -> 'Unknown'; Zone giữ nguyên.
UPSERT_LOCATION_SQL = """
INSERT INTO dds.Dim_Location
    (Location_Key, LocationID, Zone_Name, Borough_Name, Service_Zone, Geometry_Polygon)
SELECT
    l.LocationID,
    l.LocationID,
    l.Zone,
    CASE WHEN l.Borough IN ('N/A', 'Unknown') THEN 'Unknown' ELSE l.Borough END,
    CASE WHEN l.service_zone = 'N/A' THEN 'Unknown' ELSE l.service_zone END,
    b.geometry_wkt
FROM stage.stg_taxi_zone_lookup l
LEFT JOIN stage.stg_taxi_zone_boundary b USING (LocationID)
ON CONFLICT (Location_Key) DO UPDATE SET
    Zone_Name        = excluded.Zone_Name,
    Borough_Name     = excluded.Borough_Name,
    Service_Zone     = excluded.Service_Zone,
    Geometry_Polygon = excluded.Geometry_Polygon
"""


@custom
def stage_to_dds_dim(*args, **kwargs):
    """Luồng stage_to_dds_dim — nạp lại Dim_Location mỗi lượt (mục 6.1).

    Các Dim khác là SCD0, đã seed sẵn trong seed_dds_dimensions.sql.
    Luồng không dùng LSET/CET (265 dòng, nạp lại toàn bộ rất rẻ).
    """
    run_id = run_id_of(args)

    with connect() as con:
        attach_dds(con)
        with flow_run(con, run_id, FLOW) as stats:
            con.execute("BEGIN")
            rows = con.execute(UPSERT_LOCATION_SQL).fetchone()[0]
            con.execute("COMMIT")
            stats["rows"] = rows
            stats["message"] = f"Upsert {rows} zone vào Dim_Location"

    return {"run_id": run_id, "flow": FLOW, "rows": stats["rows"], "message": stats["message"]}
