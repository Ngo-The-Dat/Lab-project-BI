BEGIN TRANSACTION;

CREATE SCHEMA IF NOT EXISTS etl;

CREATE TABLE IF NOT EXISTS etl.data_flow (
    flow_code VARCHAR PRIMARY KEY,
    source_name VARCHAR NOT NULL,
    destination VARCHAR NOT NULL,
    load_type VARCHAR NOT NULL CHECK (load_type IN ('file_incremental', 'full_refresh', 'to_confirm'))
);

CREATE TABLE IF NOT EXISTS etl.dq_rule (
    rule_code VARCHAR PRIMARY KEY,
    flow_code VARCHAR NOT NULL REFERENCES etl.data_flow (flow_code),
    violation_condition VARCHAR NOT NULL,
    proposed_action VARCHAR NOT NULL,
    decision_status VARCHAR NOT NULL CHECK (decision_status IN ('documented', 'to_confirm'))
);

CREATE TABLE IF NOT EXISTS etl.event_log (
    event_id UUID PRIMARY KEY DEFAULT uuid(),
    run_id VARCHAR NOT NULL,
    flow_code VARCHAR NOT NULL REFERENCES etl.data_flow (flow_code),
    rule_code VARCHAR REFERENCES etl.dq_rule (rule_code),
    logged_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    result VARCHAR NOT NULL CHECK (result IN ('started', 'success', 'failed', 'warning')),
    rows_affected BIGINT CHECK (rows_affected >= 0),
    message VARCHAR
);

-- Proposed flow names and Staging targets from Metadata_Mapping.xlsx.
INSERT INTO etl.data_flow (flow_code, source_name, destination, load_type)
VALUES
    ('trip_to_stage', 'yellow_taxi_trips', 'stage.stg_yellow_taxi_trips', 'file_incremental'),
    ('lookup_to_stage', 'taxi_zone_lookup', 'stage.stg_taxi_zone_lookup', 'full_refresh'),
    ('boundary_to_stage', 'taxi_zone_boundary', 'stage.stg_taxi_zone_boundary', 'full_refresh'),
    ('stage_to_dds_dim', 'stage', 'dds.Dim_Location', 'full_refresh'),
    ('stage_to_dds_fact', 'stage', 'dds.Fact_TaxiTrip', 'file_incremental')
ON CONFLICT (flow_code) DO NOTHING;

INSERT INTO etl.dq_rule (rule_code, flow_code, violation_condition, proposed_action, decision_status)
VALUES
    ('TRIP_PERIOD', 'trip_to_stage', 'Pickup nằm ngoài giai đoạn 2024–2025',
     'Loại khỏi phạm vi nạp đã mô tả trong báo cáo nhóm', 'documented'),
    ('PASSENGER_UNKNOWN', 'trip_to_stage', 'passenger_count NULL hoặc bằng 0',
     'Giữ chuyến, xếp nhóm Unknown', 'documented'),
    ('TRIP_OUTLIER', 'trip_to_stage', 'dropoff <= pickup OR duration < 60s OR duration > 86400s OR trip_distance <= 0 OR trip_distance > 100 OR speed_mph > 80',
     'Gắn cờ is_outlier_trip', 'documented'),
    ('NEGATIVE_AMOUNT', 'trip_to_stage', 'fare_amount < 0 OR total_amount < 0',
     'Gắn cờ is_negative_amount', 'documented'),
    ('LOCATION_LOOKUP', 'stage_to_dds_fact', 'Mã đón hoặc trả không tra được trong Dim_Location',
     'Dùng khóa Unknown (-1) cho mã không tra được; giữ riêng mã nguồn 264/265', 'documented'),
    ('DUPLICATE_TRIP', 'stage_to_dds_fact',
     'Bản ghi trùng hoàn toàn trên 20 cột gốc (từ VendorID đến cbd_congestion_fee) khi kiểm tra trước lúc nạp Fact',
     'Giữ 1 bản ghi duy nhất khi nạp Fact_TaxiTrip; ghi cảnh báo số dòng trùng vào etl.event_log',
     'documented')
ON CONFLICT (rule_code) DO NOTHING;

COMMIT;
