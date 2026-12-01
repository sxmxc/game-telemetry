CREATE OR REPLACE VIEW telemetry.events
DEFINER = telemetry_schema SQL SECURITY DEFINER
AS
SELECT
    project_id, event_id, winner.1 AS event_name, winner.2 AS timestamp,
    winner.3 AS ingested_at, winner.4 AS player_id, winner.5 AS session_id,
    winner.6 AS run_id, winner.7 AS version, winner.8 AS balance_revision,
    winner.9 AS platform, winner.10 AS environment, winner.11 AS source,
    winner.12 AS properties
FROM (
    SELECT project_id, event_id,
        argMin(
            tuple(event_name, timestamp, ingested_at, player_id, session_id, run_id, version,
                balance_revision, platform, environment, source, properties),
            tuple(ingested_at, payload_hash)
        ) AS winner
    FROM telemetry.events_ingest
    WHERE ingested_at >= now64(6) - toIntervalDay(@RETENTION_DAYS@)
    GROUP BY project_id, event_id
);

CREATE OR REPLACE VIEW telemetry.project_activity
DEFINER = telemetry_schema SQL SECURITY DEFINER
AS
SELECT project_id, ingested_at FROM telemetry.events_ingest
WHERE ingested_at >= now64(6) - toIntervalDay(least(7, @RETENTION_DAYS@));
