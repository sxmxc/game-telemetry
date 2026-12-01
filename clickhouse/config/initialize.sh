#!/bin/bash
set -euo pipefail

retention=${TELEMETRY_RETENTION_DAYS:-90}
if [[ ! "$retention" =~ ^[1-9][0-9]{0,3}$ ]] || (( retention > 3650 )); then
    echo >&2 '{"event":"invalid_retention","maximum_days":3650}'
    exit 1
fi

ch=(clickhouse-client --host 127.0.0.1 --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD")
"${ch[@]}" --multiquery <<'SQL'
CREATE DATABASE IF NOT EXISTS telemetry;
CREATE TABLE IF NOT EXISTS telemetry.schema_migrations (
    version UInt16,
    retention_days UInt16,
    applied_at DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = MergeTree ORDER BY (version, applied_at);
SQL

current=$("${ch[@]}" --query='SELECT max(version) FROM telemetry.schema_migrations')
previous_retention=$("${ch[@]}" --query='SELECT argMax(retention_days, applied_at) FROM telemetry.schema_migrations')
for file in /opt/telemetry/migrations/[0-9]*_*.sql; do
    version=${file##*/}
    version=${version%%_*}
    version=$((10#$version))
    if (( version > current )); then
        sed "s/@RETENTION_DAYS@/$retention/g" "$file" | "${ch[@]}" --multiquery
        # Zero marks that the retention-dependent views still need to be reconciled.
        "${ch[@]}" --query="INSERT INTO telemetry.schema_migrations (version, retention_days) VALUES ($version, 0)"
        current=$version
        previous_retention=0
    fi
done

# Persist concrete values in DDL. ClickHouse treats placeholders in a view
# definition as parameters that the caller would have to supply at query time.
"${ch[@]}" --query="
    ALTER TABLE telemetry.events_ingest MODIFY TTL
    toDateTime(ingested_at) + INTERVAL $retention DAY
    SETTINGS materialize_ttl_after_modify = 0"
sed "s/@RETENTION_DAYS@/$retention/g" /opt/telemetry/views.sql | "${ch[@]}" --multiquery
if (( previous_retention != retention )); then
    "${ch[@]}" --query="INSERT INTO telemetry.schema_migrations (version, retention_days) VALUES ($current, $retention)"
fi

analytics_users=telemetry_grafana
for entry in \
    'telemetry_writer:TELEMETRY_WRITER_PASSWORD' \
    'telemetry_activity:TELEMETRY_ACTIVITY_PASSWORD' \
    'telemetry_grafana:TELEMETRY_GRAFANA_DB_PASSWORD' \
    'telemetry_monitor:TELEMETRY_MONITOR_DB_PASSWORD' \
    'telemetry_mcp:TELEMETRY_MCP_DB_PASSWORD'; do
    user=${entry%%:*}
    variable=${entry#*:}
    password=${!variable}
    if [[ "$user" == telemetry_mcp ]]; then
        if [[ -z "$password" ]]; then
            "${ch[@]}" --query='DROP USER IF EXISTS telemetry_mcp'
            continue
        fi
        analytics_users+=', telemetry_mcp'
    fi
    if (( ${#password} < 24 )); then
        echo >&2 "{\"event\":\"invalid_database_password\",\"variable\":\"$variable\"}"
        exit 1
    fi
    hashed=$(printf '%s' "$password" | sha256sum)
    hashed=${hashed%% *}
    "${ch[@]}" --multiquery --param_hash="$hashed" <<SQL
CREATE USER IF NOT EXISTS $user IDENTIFIED WITH sha256_hash BY {hash:String};
ALTER USER $user IDENTIFIED WITH sha256_hash BY {hash:String};
SQL
done

"${ch[@]}" --multiquery <<SQL
ALTER USER telemetry_writer SETTINGS
    allow_ddl = 0, max_execution_time = 20, max_memory_usage = 536870912,
    max_concurrent_queries_for_user = 12, async_insert = 0;
ALTER USER telemetry_activity SETTINGS
    readonly = 1, allow_ddl = 0, max_execution_time = 3, max_memory_usage = 134217728,
    max_result_rows = 10000, max_rows_to_read = 10000000, max_threads = 2,
    max_concurrent_queries_for_user = 4;
ALTER USER $analytics_users, telemetry_monitor SETTINGS
    readonly = 1, allow_ddl = 0, max_execution_time = 15 MIN 1 MAX 30 CHANGEABLE_IN_READONLY, max_memory_usage = 536870912,
    max_result_rows = 10000, max_result_bytes = 16777216, max_rows_to_read = 20000000,
    max_threads = 4, max_concurrent_queries_for_user = 8;
ALTER USER telemetry_monitor ADD SETTINGS skip_unavailable_shards = 0 MIN 0 MAX 1 CHANGEABLE_IN_READONLY;

GRANT INSERT ON telemetry.events_ingest TO telemetry_writer;
GRANT SELECT ON telemetry.project_activity TO telemetry_activity;
GRANT SELECT ON telemetry.events TO $analytics_users;

-- Metrics and metadata for the provisioned ClickHouse monitoring dashboards.
GRANT SHOW TABLES, SHOW COLUMNS ON telemetry.* TO telemetry_monitor;
-- The bundled Cloud overview uses clusterAllReplicas(default, ...).
-- The server's remote_url_allow_hosts restricts ad hoc remote destinations.
GRANT READ ON REMOTE TO telemetry_monitor;
GRANT SELECT ON system.metric_log TO telemetry_monitor;
GRANT SELECT ON system.asynchronous_metric_log TO telemetry_monitor;
GRANT SELECT(name, engine) ON system.databases TO telemetry_monitor;
GRANT SELECT(database, name, engine, total_rows) ON system.tables TO telemetry_monitor;
GRANT SELECT(database, table) ON system.columns TO telemetry_monitor;
GRANT SELECT ON system.detached_parts TO telemetry_monitor;
GRANT SELECT(source, type, status) ON system.dictionaries TO telemetry_monitor;
GRANT SELECT ON system.disks TO telemetry_monitor;
GRANT SELECT ON system.parts TO telemetry_monitor;
GRANT SELECT ON system.clusters TO telemetry_monitor;
GRANT SELECT ON system.merges TO telemetry_monitor;
GRANT SELECT(database, table, mutation_id, command, create_time, parts_to_do_names, is_done,
    latest_failed_part, latest_fail_time, latest_fail_reason)
    ON system.mutations TO telemetry_monitor;
GRANT SELECT ON system.replicas TO telemetry_monitor;
GRANT SELECT(type, event_time, query_start_time, query_duration_ms, initial_user, query_id, query_kind, query,
    normalized_query_hash, memory_usage, read_rows, read_bytes, written_rows, written_bytes, result_rows, result_bytes)
    ON system.query_log TO telemetry_monitor;
SQL
