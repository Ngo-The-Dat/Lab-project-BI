import os
import tempfile
from pathlib import Path

import duckdb
import pandas as pd

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom

ROOT = Path(os.environ.get("USER_CODE_PATH", "/home/src"))
SQL_DIR = ROOT / "sql"
SAMPLE_PARQUET = (
    ROOT / "dataset" / "Yellow Taxi Trip Record Data" / "2025"
    / "yellow_tripdata_2025-01.parquet"
)

STAGE_SCRIPTS = ("init_metadata.sql", "extend_metadata.sql", "create_stage.sql")
DDS_SCRIPTS = ("create_dds.sql", "seed_dds_dimensions.sql")

EXPECTED_TABLES = {
    "stage": {
        ("etl", "metadata"), ("etl", "loaded_files"), ("etl", "data_flow"),
        ("etl", "dq_rule"), ("etl", "event_log"),
        ("stage", "stg_yellow_taxi_trips"), ("stage", "stg_taxi_zone_lookup"),
        ("stage", "stg_taxi_zone_boundary"),
    },
    "dds": {
        ("main", "Dim_Date"), ("main", "Dim_Time"), ("main", "Dim_Location"),
        ("main", "Dim_Vendor"), ("main", "Dim_RateCode"), ("main", "Dim_PaymentType"),
        ("main", "Dim_TripProfile"), ("main", "Fact_TaxiTrip"),
    },
}

# 2024 (366 ngày) + 2025 (365) + 2026 (365) + dòng -1
EXPECTED_DDS_ROWS = {
    "Dim_Date": 1097, "Dim_Time": 25, "Dim_Location": 1, "Dim_Vendor": 5,
    "Dim_RateCode": 8, "Dim_PaymentType": 8, "Dim_TripProfile": 20,
    "Fact_TaxiTrip": 0,
}

# Khóa ngoại của Fact -> (bảng Dim, khóa Dim). Dùng cho kiểm tra khóa "mồ côi".
FACT_FOREIGN_KEYS = {
    "Pickup_Date_Key": ("Dim_Date", "Date_Key"),
    "Dropoff_Date_Key": ("Dim_Date", "Date_Key"),
    "Pickup_Time_Key": ("Dim_Time", "Time_Key"),
    "Dropoff_Time_Key": ("Dim_Time", "Time_Key"),
    "PU_Location_Key": ("Dim_Location", "Location_Key"),
    "DO_Location_Key": ("Dim_Location", "Location_Key"),
    "Vendor_Key": ("Dim_Vendor", "Vendor_Key"),
    "RateCode_Key": ("Dim_RateCode", "RateCode_Key"),
    "Payment_Type_Key": ("Dim_PaymentType", "Payment_Type_Key"),
    "Trip_Profile_Key": ("Dim_TripProfile", "Trip_Profile_Key"),
}


def run_scripts(db_path, scripts):
    with duckdb.connect(str(db_path)) as con:
        for filename in scripts:
            con.execute((SQL_DIR / filename).read_text(encoding="utf-8"))


def table_counts(db_path):
    with duckdb.connect(str(db_path), read_only=True) as con:
        tables = con.execute("""
            SELECT table_schema, table_name FROM information_schema.tables
            WHERE table_type = 'BASE TABLE'
        """).fetchall()
        return {
            (s, t): con.execute(f'SELECT count(*) FROM "{s}"."{t}"').fetchone()[0]
            for s, t in tables
        }


def column_names(con, schema, table):
    return [r[0] for r in con.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_schema = ? AND table_name = ?
        ORDER BY ordinal_position
    """, [schema, table]).fetchall()]


@custom
def test_warehouse(*args, **kwargs):
    """Kiểm thử script tạo CSDL trên thư mục tạm — không đụng tới warehouse/ thật."""
    results = []

    with tempfile.TemporaryDirectory() as tmp:
        stage_db = Path(tmp) / "taxi_stage.duckdb"
        dds_db = Path(tmp) / "taxi_dds.duckdb"

        # Ca 1: Chạy toàn bộ script 2 lần -> cấu trúc và số dòng không đổi.
        run_scripts(stage_db, STAGE_SCRIPTS)
        run_scripts(dds_db, DDS_SCRIPTS)
        first = (table_counts(stage_db), table_counts(dds_db))
        run_scripts(stage_db, STAGE_SCRIPTS)
        run_scripts(dds_db, DDS_SCRIPTS)
        second = (table_counts(stage_db), table_counts(dds_db))
        assert first == second, (first, second)
        results.append((1, "Chạy script 2 lần", "PASS",
                        "Không lỗi, không sinh bảng hay dòng trùng."))

        # Ca 2: Đủ bảng ở đúng file/schema.
        stage_tables, dds_tables = set(second[0]), set(second[1])
        assert stage_tables == EXPECTED_TABLES["stage"], stage_tables
        assert dds_tables == EXPECTED_TABLES["dds"], dds_tables
        results.append((2, "Danh mục bảng", "PASS",
                        f"Stage: {len(stage_tables)} bảng (etl + stage). "
                        f"DDS: {len(dds_tables)} bảng (7 Dim + Fact)."))

        # Ca 3: Số dòng seed của các Dim tĩnh.
        dds_rows = {t: n for (_, t), n in second[1].items()}
        assert dds_rows == EXPECTED_DDS_ROWS, dds_rows
        assert second[0][("etl", "dq_rule")] == 6, second[0]
        results.append((3, "Seed Dim tĩnh", "PASS",
                        "Date 1097, Time 25, Vendor 5, RateCode 8, PaymentType 8, "
                        "TripProfile 20, Location 1 (-1); Fact rỗng."))

        with duckdb.connect(str(dds_db)) as con:
            # Ca 4: Dim_Date liên tục, đúng thuộc tính lịch.
            gaps = con.execute("""
                SELECT count(*) - (max(Full_Date) - min(Full_Date) + 1)
                FROM Dim_Date WHERE Date_Key <> -1
            """).fetchone()[0]
            samples = con.execute("""
                SELECT Date_Key, Day_Of_Week_Num, Day_Of_Week_Name, Is_Weekend,
                       Month_Name, Quarter_Name, Year
                FROM Dim_Date WHERE Date_Key IN (20240101, 20250105, 20251231)
                ORDER BY Date_Key
            """).fetchall()
            assert gaps == 0, gaps
            assert samples == [
                (20240101, 1, "Monday", "Weekday", "January", "Q1", 2024),
                (20250105, 7, "Sunday", "Weekend", "January", "Q1", 2025),
                (20251231, 3, "Wednesday", "Weekday", "December", "Q4", 2025),
            ], samples
            results.append((4, "Dim_Date", "PASS",
                            "Liên tục 2024-01-01 -> 2026-12-31, thứ/tuần/quý đúng."))

            # Ca 5: Dim_Time chia buổi đúng mốc và khóa TripProfile đúng công thức.
            buckets = con.execute("""
                SELECT Time_Of_Day_Bucket, min(Hour_24), max(Hour_24), count(*)
                FROM Dim_Time WHERE Time_Key <> -1
                GROUP BY ALL ORDER BY min(Time_Of_Day_Sort)
            """).fetchall()
            bad_profile = con.execute("""
                SELECT count(*) FROM Dim_TripProfile
                WHERE Trip_Profile_Key <> Passenger_Group_Code * 5 + Distance_Band_Code + 1
            """).fetchone()[0]
            assert buckets == [
                ("Morning", 6, 11, 6), ("Afternoon", 12, 17, 6),
                ("Evening", 18, 21, 4), ("Night", 0, 23, 8),
            ], buckets
            assert bad_profile == 0, bad_profile
            results.append((5, "Dim_Time, Dim_TripProfile", "PASS",
                            "4 buổi đủ 24 giờ; 20 khóa TripProfile đúng công thức."))

            # Ca 6: Fact sinh khóa tự tăng, trip_count = 1, không có khóa mồ côi.
            fk_cols = ", ".join(FACT_FOREIGN_KEYS)
            insert_fact = f"""
                INSERT INTO Fact_TaxiTrip ({fk_cols},
                    is_outlier_trip, is_negative_amount, is_flex_fare, Source_File)
                VALUES (20250105, 20250105, 18, 18, ?, -1, 2, 1, 2, 7,
                        FALSE, FALSE, FALSE, 'test')
            """
            con.execute(insert_fact, [-1])
            keys = con.execute("""
                SELECT min(Trip_Fact_Key), max(Trip_Fact_Key), sum(trip_count)
                FROM Fact_TaxiTrip
            """).fetchone()
            orphans = {
                col: con.execute(f"""
                    SELECT count(*) FROM Fact_TaxiTrip f
                    ANTI JOIN {dim} d ON f.{col} = d.{key}
                """).fetchone()[0]
                for col, (dim, key) in FACT_FOREIGN_KEYS.items()
            }
            assert keys == (1, 1, 1), keys
            assert set(orphans.values()) == {0}, orphans
            results.append((6, "Fact_TaxiTrip", "PASS",
                            "Khóa tự tăng bắt đầu từ 1; trip_count = 1; "
                            "không có khóa mồ côi."))

            # Ca 7: Ràng buộc PK/FK trên Fact chặn dữ liệu sai.
            def rejected(sql, params=None):
                try:
                    con.execute(sql, params or [])
                except duckdb.ConstraintException as exc:
                    return str(exc).splitlines()[0]
                raise AssertionError(f"Không bị chặn: {sql.strip()[:80]}")

            fk_cases = {
                col: rejected(
                    f"INSERT INTO Fact_TaxiTrip ({fk_cols}, is_outlier_trip, "
                    "is_negative_amount, is_flex_fare, Source_File) VALUES ("
                    + ", ".join("999999" if c == col else str(v) for c, v in zip(
                        FACT_FOREIGN_KEYS,
                        (20250105, 20250105, 18, 18, -1, -1, 2, 1, 2, 7)))
                    + ", FALSE, FALSE, FALSE, 'test')"
                )
                for col in FACT_FOREIGN_KEYS
            }
            pk_msg = rejected(f"""
                INSERT INTO Fact_TaxiTrip (Trip_Fact_Key, {fk_cols},
                    is_outlier_trip, is_negative_amount, is_flex_fare, Source_File)
                VALUES (1, 20250105, 20250105, 18, 18, -1, -1, 2, 1, 2, 7,
                        FALSE, FALSE, FALSE, 'dup')
            """)
            del_msg = rejected("DELETE FROM Dim_Location WHERE Location_Key = -1")
            con.execute("UPDATE Dim_Location SET Zone_Name = 'Unknown zone' "
                        "WHERE Location_Key = -1")  # SCD1 vẫn được phép
            assert all("foreign key" in m.lower() for m in fk_cases.values()), fk_cases
            assert "primary key" in pk_msg.lower() or "duplicate" in pk_msg.lower(), pk_msg
            assert "foreign key" in del_msg.lower() or "referenced" in del_msg.lower(), del_msg
            assert con.execute("SELECT count(*) FROM Fact_TaxiTrip").fetchone()[0] == 1
            results.append((7, "Ràng buộc PK/FK của Fact", "PASS",
                            f"Chặn khóa lạ ở cả {len(fk_cases)} FK, chặn trùng "
                            "Trip_Fact_Key, chặn xóa Dim đang được tham chiếu; "
                            "UPDATE thuộc tính Dim (SCD1) vẫn chạy."))

        # Ca 8: 20 cột gốc của Stage khớp schema Parquet 2025 (20 cột).
        if SAMPLE_PARQUET.is_file():
            with duckdb.connect(str(stage_db), read_only=True) as con:
                stage_cols = column_names(con, "stage", "stg_yellow_taxi_trips")[:20]
                source_cols = [r[0] for r in con.execute(
                    "DESCRIBE SELECT * FROM read_parquet(?)", [str(SAMPLE_PARQUET)]
                ).fetchall()]
            assert [c.lower() for c in stage_cols] == [c.lower() for c in source_cols], (
                stage_cols, source_cols)
            results.append((8, "Stage khớp nguồn", "PASS",
                            "20 cột đầu của stg_yellow_taxi_trips trùng tên cột Parquet "
                            "(không phân biệt hoa/thường)."))
        else:
            results.append((8, "Stage khớp nguồn", "SKIP",
                            f"Không tìm thấy {SAMPLE_PARQUET.name}."))

        # Ca 9: Một giao dịch không ghi được vào 2 file DuckDB -> lý do đặt
        # metadata (etl) chung file với stage.
        with duckdb.connect(str(stage_db)) as con:
            con.execute(f"ATTACH '{dds_db}' AS dds")
            con.execute("BEGIN")
            con.execute("""
                INSERT INTO etl.event_log (run_id, flow_code, result)
                VALUES ('test-cross-db', 'stage_to_dds_fact', 'started')
            """)
            try:
                con.execute("INSERT INTO dds.Dim_Time VALUES (-2, NULL, 'X', 0)")
            except duckdb.Error as exc:
                message = str(exc)
            else:
                raise AssertionError("DuckDB cho phép ghi 2 database trong 1 giao dịch.")
            finally:
                con.execute("ROLLBACK")
        results.append((9, "Giao dịch chéo 2 file", "PASS",
                        "DuckDB từ chối ghi etl + DDS trong cùng giao dịch: "
                        + message.splitlines()[0][:120]))

    return pd.DataFrame(results, columns=["ca", "tinh_huong", "ket_qua", "chi_tiet"])
