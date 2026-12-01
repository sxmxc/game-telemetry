CREATE TABLE IF NOT EXISTS telemetry.events_ingest (
    project_id UUID,
    event_id UUID,
    event_name LowCardinality(String),
    timestamp DateTime64(6, 'UTC') CODEC(Delta, ZSTD(1)),
    ingested_at DateTime64(6, 'UTC') CODEC(Delta, ZSTD(1)),
    payload_hash FixedString(64),
    player_id Nullable(String),
    session_id Nullable(String),
    run_id Nullable(String),
    version LowCardinality(Nullable(String)),
    balance_revision LowCardinality(Nullable(String)),
    platform LowCardinality(Nullable(String)),
    environment LowCardinality(Nullable(String)),
    source LowCardinality(Nullable(String)),
    properties String CODEC(ZSTD(3))
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(ingested_at)
ORDER BY (project_id, event_id, ingested_at)
TTL toDateTime(ingested_at) + INTERVAL @RETENTION_DAYS@ DAY
SETTINGS fsync_after_insert = 1, fsync_part_directory = 1;
