import geopandas as gpd
import pandas as pd

from lab_project_bi.utils.etl import (
    DATASET_DIR, connect, flow_run, load_if_changed, relative_to_dataset,
    run_id_of, sha256_files,
)

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

FLOW = "boundary_to_stage"
SOURCE = "taxi_zone_boundary"
SHAPEFILE = DATASET_DIR / "taxi_zones" / "taxi_zones.shp"
# Hình học nằm trong .shp, thuộc tính (LocationID, zone, borough) nằm trong .dbf:
# SHA tính trên cả hai để phát hiện thay đổi ở bất kỳ phần nào (R4).
HASHED_PARTS = (SHAPEFILE, SHAPEFILE.with_suffix(".dbf"))


def read_boundary():
    """Đọc shapefile, đổi EPSG:2263 -> WGS84 (EPSG:4326), trả về DataFrame có WKT."""
    gdf = gpd.read_file(SHAPEFILE).to_crs(epsg=4326)
    return pd.DataFrame({
        "LocationID": gdf["LocationID"].astype("int32"),
        "zone": gdf["zone"],
        "borough": gdf["borough"],
        "geometry_wkt": gdf.geometry.to_wkt(),
    })


@custom
def boundary_to_stage(*args, **kwargs):
    """Luồng boundary_to_stage — full refresh khi shapefile đổi (mục 5.3)."""
    run_id = run_id_of(args)
    source_file = relative_to_dataset(SHAPEFILE)
    sha = sha256_files(*HASHED_PARTS)

    def load(con):
        con.register("boundary_df", read_boundary())
        con.execute("DELETE FROM stage.stg_taxi_zone_boundary")
        con.execute("""
            INSERT INTO stage.stg_taxi_zone_boundary
                (LocationID, zone, borough, geometry_wkt, source_file)
            SELECT LocationID, zone, borough, geometry_wkt, ?
            FROM boundary_df
        """, [source_file])
        con.unregister("boundary_df")
        return con.execute("SELECT count(*) FROM stage.stg_taxi_zone_boundary").fetchone()[0]

    with connect() as con:
        with flow_run(con, run_id, FLOW, SOURCE) as stats:
            rows = load_if_changed(con, run_id, FLOW, SOURCE, source_file, sha, load)
            if rows is None:
                stats["message"] = f"Bỏ qua {source_file}: SHA-256 không đổi"
            else:
                stats["rows"] = rows
                stats["message"] = f"Nạp {source_file}"

    return {"run_id": run_id, "flow": FLOW, "rows": stats["rows"], "message": stats["message"]}
