import uuid
from datetime import datetime, timezone

from lab_project_bi.utils.etl import BUILD_PLAN, TMP_DIR, run_scripts

if "custom" not in globals():
    from mage_ai.data_preparation.decorators import custom


@custom
def prepare(*args, **kwargs):
    """Phần 1 — Chuẩn bị (implementation-plan.md mục 4).

    1. Chạy lại các script trong sql/ (an toàn khi chạy lại) để pipeline tự
       chạy được cả khi chưa chạy init_warehouse.
    2. Tạo thư mục tạm cho DuckDB tràn dữ liệu ra đĩa.
    3. Sinh run_id truyền xuống các block sau.

    Không đặt cet ở đây: mỗi luồng tự đặt cet khi bắt đầu (xem R1, mục 11).
    """
    for db_path, scripts in BUILD_PLAN:
        run_scripts(db_path, scripts)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    started_at = datetime.now(timezone.utc)
    run_id = f"{started_at:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    return {"run_id": run_id, "started_at": started_at.isoformat()}
