"""Hàm dùng chung cho pipeline etl_taxi.

Block Mage import bằng: from lab_project_bi.utils.etl import ...
Lưu ý: Mage giữ module đã import trong kernel; sửa file này xong cần
restart kernel (hoặc chạy pipeline bằng trigger/CLI) để nhận bản mới.
"""
import hashlib
import os
from contextlib import contextmanager
from pathlib import Path

import duckdb

ROOT = Path(os.environ.get("USER_CODE_PATH", "/home/src"))
SQL_DIR = ROOT / "sql"
DATASET_DIR = ROOT / "dataset"
WAREHOUSE_DIR = ROOT / "warehouse"
TMP_DIR = WAREHOUSE_DIR / "tmp"

# Metadata (schema etl) nằm chung file với Staging: DuckDB chỉ cho 1 giao dịch
# ghi vào 1 database, mà nạp 1 file vào stage và ghi etl.loaded_files phải
# cùng COMMIT/ROLLBACK. Xem sql/README.md.
STAGE_DB = WAREHOUSE_DIR / "taxi_stage.duckdb"
DDS_DB = WAREHOUSE_DIR / "taxi_dds.duckdb"

# Giới hạn RAM của DuckDB cho ETL, đặt qua biến môi trường (docker-compose.yml).
# 4GB: cần ~7GB RAM trống trên máy (đóng bớt ứng dụng trước khi chạy).
# 2GB không đủ cho chỉ mục PK + 10 FK của Fact: hết bộ nhớ ở ~46 triệu dòng.
MEMORY_LIMIT = os.environ.get("ETL_MEMORY_LIMIT", "4GB")

BUILD_PLAN = (
    (STAGE_DB, ("init_metadata.sql", "extend_metadata.sql", "create_stage.sql")),
    (DDS_DB, ("create_dds.sql", "seed_dds_dimensions.sql")),
)


# ---------------------------------------------------------------------------
# Kết nối và khởi tạo
# ---------------------------------------------------------------------------
def run_scripts(db_path, scripts, sql_dir=SQL_DIR):
    """Chạy lần lượt các script SQL trên 1 file DuckDB (script tự quản lý transaction)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as con:
        for filename in scripts:
            con.execute((sql_dir / filename).read_text(encoding="utf-8"))


def connect(db_path=STAGE_DB):
    """Kết nối ETL: giới hạn RAM, cho phép tràn ra đĩa, không giữ thứ tự chèn."""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), config={
        "memory_limit": MEMORY_LIMIT,
        "temp_directory": str(TMP_DIR),
        "preserve_insertion_order": False,
    })


def attach_dds(con):
    """Gắn taxi_dds.duckdb vào kết nối stage với alias dds.

    Một giao dịch chỉ được ghi vào MỘT file: nạp DDS trong giao dịch riêng,
    log vào etl (file stage) sau khi COMMIT.
    """
    con.execute(f"ATTACH '{DDS_DB}' AS dds")


def run_id_of(upstream):
    """Lấy run_id từ output của block phía trên (dict có khóa run_id)."""
    if not upstream or not isinstance(upstream[0], dict) or "run_id" not in upstream[0]:
        raise ValueError("Block cần chạy sau block có output {'run_id': ...} (bắt đầu từ prepare).")
    return upstream[0]["run_id"]


# ---------------------------------------------------------------------------
# Nhận diện file
# ---------------------------------------------------------------------------
def sha256_files(*paths):
    """SHA-256 trên nội dung các file nối nhau theo thứ tự (đọc theo khối 1 MB)."""
    digest = hashlib.sha256()
    for path in paths:
        with open(path, "rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def relative_to_dataset(path):
    return Path(path).relative_to(DATASET_DIR).as_posix()


def previous_sha(con, source_name, source_file):
    row = con.execute("""
        SELECT file_sha256 FROM etl.loaded_files
        WHERE source_name = ? AND source_file = ?
    """, [source_name, source_file]).fetchone()
    return row[0] if row else None


def record_file(con, source_name, source_file, sha, rows):
    """Ghi/cập nhật etl.loaded_files. Gọi BÊN TRONG giao dịch nạp stage."""
    con.execute("""
        INSERT INTO etl.loaded_files (source_name, source_file, file_sha256, rows_loaded)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (source_name, source_file) DO UPDATE SET
            file_sha256 = excluded.file_sha256,
            loaded_at   = now(),  -- CURRENT_TIMESTAMP bị DuckDB hiểu là tên cột ở đây
            rows_loaded = excluded.rows_loaded
    """, [source_name, source_file, sha, rows])


# ---------------------------------------------------------------------------
# Log và mốc LSET/CET
# ---------------------------------------------------------------------------
FLOW_DONE = "Hoàn tất — "


def log_event(con, run_id, flow_code, result, rows=None, message=None, rule_code=None):
    con.execute("""
        INSERT INTO etl.event_log (run_id, flow_code, rule_code, result, rows_affected, message)
        VALUES (?, ?, ?, ?, ?, ?)
    """, [run_id, flow_code, rule_code, result, rows, message])


def _rollback_if_open(con):
    try:
        con.execute("ROLLBACK")
    except duckdb.Error:
        pass  # không có giao dịch đang mở


@contextmanager
def flow_run(con, run_id, flow_code, source_name=None):
    """Bao một luồng: begin (cet = now, log started) → thân luồng → end (lset = cet, log success).

    source_name=None: luồng không dùng LSET/CET (vd. stage_to_dds_dim).
    Thân luồng cộng số dòng vào stats["rows"] và có thể đặt stats["message"].
    Khi lỗi: ROLLBACK giao dịch đang mở, log failed, raise lại để Mage báo lỗi;
    lset giữ nguyên nên lượt sau làm lại từ chỗ dừng.
    """
    if source_name:
        con.execute(
            "UPDATE etl.metadata SET cet = now() WHERE source_name = ?", [source_name]
        )
    log_event(con, run_id, flow_code, "started")

    stats = {"rows": 0, "message": None}
    try:
        yield stats
    except Exception as exc:
        _rollback_if_open(con)
        try:
            log_event(con, run_id, flow_code, "failed", message=f"{type(exc).__name__}: {exc}")
        except duckdb.Error:
            # Kết nối có thể không dùng được nữa (vd. DuckDB hết bộ nhớ): bỏ qua log,
            # để lỗi gốc bên dưới vẫn được báo ra cho Mage.
            pass
        raise

    if source_name:
        con.execute(
            "UPDATE etl.metadata SET lset = cet WHERE source_name = ?", [source_name]
        )
    # Tiền tố FLOW_DONE phân biệt dòng tổng kết của luồng với 'success' của từng file;
    # finalize dựa vào nó để biết luồng chạy hết hay dừng giữa chừng.
    log_event(con, run_id, flow_code, "success", rows=stats["rows"],
              message=f"{FLOW_DONE}{stats['message'] or ''}")


def load_if_changed(con, run_id, flow_code, source_name, source_file, sha, load):
    """Khung nạp 1 file vào stage (mục 5.1 của implementation-plan.md).

    - SHA trùng lần nạp trước → bỏ qua, trả về None.
    - Ngược lại: trong 1 giao dịch gọi load(con) (tự DELETE + INSERT, trả về số dòng),
      rồi ghi etl.loaded_files; COMMIT. Nếu file đã từng nạp với SHA khác → log warning (D2).
    """
    prev = previous_sha(con, source_name, source_file)
    if prev == sha:
        return None

    con.execute("BEGIN")
    rows = load(con)
    record_file(con, source_name, source_file, sha, rows)
    con.execute("COMMIT")

    if prev is not None:
        log_event(con, run_id, flow_code, "warning", rows=rows,
                  message=f"Nạp lại {source_file} do SHA-256 thay đổi")
    return rows
