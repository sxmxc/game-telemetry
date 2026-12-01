FROM grafana/grafana:13.3.2
USER root
RUN apk add --no-cache python3
COPY import_clickhouse_dashboards.py /opt/telemetry/import_clickhouse_dashboards.py
USER grafana
