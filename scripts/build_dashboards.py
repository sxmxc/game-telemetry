#!/usr/bin/env python3
"""Regenerate the six provisioned Grafana dashboard JSON definitions."""
import json
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[1] / "grafana" / "dashboards"
DS = {"type": "grafana-clickhouse-datasource", "uid": "telemetry-clickhouse"}
TIME = "$__timeFilter_ms(timestamp)"
SOURCE = "telemetry.events"
DIMENSIONS = {
    "version": "Version", "balance_revision": "Balance revision",
    "environment": "Environment", "platform": "Platform", "source": "Source",
}


def selected(name):
    # The formatter escapes '$', so values cannot terminate a ClickHouse heredoc.
    return "decodeURLComponent($$${" + name + ":percentencode}$$)"


def encoded(column):
    return f"concat('v', hex({column}))"


def filter_value(column, variable=None):
    values = f"splitByChar(',', {selected(variable or column)})"
    return f"has({values}, '~') OR has({values}, coalesce({encoded(f'toString({column})')}, '~missing'))"


def where(*variables, time=True):
    conditions = [TIME] if time else []
    conditions += [f"({filter_value(col)})" for col in variables]
    return " AND ".join(conditions)


def variable(name, label, query, *, multi=False):
    return {
        "name": name, "label": label, "type": "query", "datasource": DS, "refresh": 2,
        "query": query, "definition": query, "multi": multi,
        "includeAll": True, "allValue": "~", "current": {"text": "All", "value": "$__all"},
        "options": [], "sort": 0,
    }


def dimension_variables(multi=()):
    names = []
    variables = []
    for name, label in {"project_id": "Project", **DIMENSIONS}.items():
        column = f"toString({name})"
        query = (
            f"SELECT coalesce({encoded(column)}, '~missing') AS __value, "
            f"coalesce({column}, '∅ Missing') AS __text FROM {SOURCE} "
            f"WHERE {where(*names)} GROUP BY __text, __value ORDER BY count() DESC, __text LIMIT 150"
        )
        variables.append(variable(name, label, query, multi=name in multi))
        names.append(name)
    return variables, names


def event_variable(variables, filters):
    query = (
        f"SELECT {encoded('event_name')} AS __value, event_name AS __text FROM {SOURCE} "
        f"WHERE {where(*filters)} GROUP BY __text, __value ORDER BY count() DESC, __text LIMIT 150"
    )
    variables.append(variable("event_name", "Event", query))
    filters.append("event_name")


def property_variable(variables, name, label, filters, *, numeric=False):
    typed = " AND JSONType(pair.2) IN ('Int64', 'UInt64', 'Double')" if numeric else ""
    query = (
        f"SELECT {encoded('pair.1')} AS __value, pair.1 AS __text FROM "
        f"(SELECT arrayJoin(JSONExtractKeysAndValuesRaw(properties)) AS pair FROM {SOURCE} WHERE {where(*filters)}) "
        f"WHERE 1{typed} GROUP BY __text, __value ORDER BY count() DESC, __text LIMIT 150"
    )
    variables.append(variable(name, label, query))


def property_key(name):
    return f"unhex(substring({selected(name)}, 2))"


def property_raw(name):
    return f"JSONExtractRaw(properties, {property_key(name)})"


def property_type(name):
    return f"JSONType(properties, {property_key(name)})"


def property_group(name):
    raw = property_raw(name)
    return f"multiIf({selected(name)} = '~', 'All observations', {raw} = '', '∅ Missing', {raw})"


def property_selected(name):
    return f"startsWith({selected(name)}, 'v')"


def numeric_source(filters, group=None):
    raw = property_raw("numeric_property")
    listed = f"JSONHas(properties, {property_key('numeric_property')})"
    numeric = f"IF({property_type('numeric_property')} IN ('Int64', 'UInt64', 'Double'), toFloat64OrNull({raw}), NULL)"
    extra = f", {property_group(group)} AS property_group" if group else ""
    return (
        f"(SELECT timestamp, version, balance_revision, {listed} AS present, {numeric} AS sample{extra} "
        f"FROM {SOURCE} WHERE {where(*filters)} AND {property_selected('numeric_property')})"
    )


def target(sql, timeseries):
    return {
        "refId": "A", "datasource": DS, "editorType": "sql", "queryType": "timeseries" if timeseries else "table",
        "format": 0 if timeseries else 1, "rawSql": sql,
    }


class Dashboard:
    def __init__(self, uid, title, description, variables):
        self.uid = uid
        self.title = title
        self.description = description
        self.variables = variables
        self.panels = []
        self.x = self.y = self.row_height = 0

    def panel(self, title, sql, *, kind="table", width=24, height=8, description=None, unit=None):
        if self.x + width > 24:
            self.x, self.y = 0, self.y + self.row_height
            self.row_height = 0
        config = {"defaults": {**({"unit": unit} if unit else {})}, "overrides": []}
        options = {}
        if kind == "stat":
            options = {"graphMode": "none", "colorMode": "none", "reduceOptions": {"calcs": ["lastNotNull"]}}
        if kind == "table":
            options = {"showHeader": True, "cellHeight": "sm"}
        panel = {
            "id": len(self.panels) + 1, "type": kind, "title": title, "datasource": DS,
            "targets": [target(sql, kind == "timeseries")],
            "gridPos": {"x": self.x, "y": self.y, "w": width, "h": height},
            "options": options, "fieldConfig": config,
        }
        if description:
            panel["description"] = description
        self.panels.append(panel)
        self.x += width
        self.row_height = max(self.row_height, height)

    def write(self):
        document = {
            "uid": self.uid, "title": self.title, "description": self.description,
            "schemaVersion": 41, "version": 1, "editable": False, "tags": ["telemetry"],
            "timezone": "utc", "time": {"from": "now-24h", "to": "now"}, "refresh": "",
            "templating": {"list": self.variables}, "panels": self.panels,
        }
        (OUTPUT / f"{self.uid}.json").write_text(json.dumps(document, indent=2) + "\n")


def overview():
    variables, filters = dimension_variables()
    scope = where(*filters)
    dash = Dashboard("telemetry-overview", "Telemetry Overview", "Explore activity across telemetry projects.", variables)
    for label, expression in [
        ("Total events", "count()"),
        ("Identified players", "uniqExactIf(tuple(project_id, player_id), isNotNull(player_id))"),
        ("Distinct sessions", "uniqExactIf(tuple(project_id, session_id), isNotNull(session_id))"),
        ("Distinct runs", "uniqExactIf(tuple(project_id, run_id), isNotNull(run_id))"),
    ]:
        dash.panel(label, f"SELECT {expression} AS value FROM {SOURCE} WHERE {scope}", kind="stat", width=6, height=4)
    dash.panel("Event volume", f"SELECT $__timeInterval_ms(timestamp) AS time, count() AS events FROM {SOURCE} WHERE {scope} GROUP BY time ORDER BY time", kind="timeseries")
    for col, label in {"event_name": "Event", **DIMENSIONS}.items():
        dash.panel(f"{label} distribution",
                   f"SELECT coalesce({col}, '∅ Missing') AS label, count() AS events FROM {SOURCE} "
                   f"WHERE {scope} GROUP BY label ORDER BY events DESC, label LIMIT 30", width=8, height=7)
    dash.write()


def events():
    variables, filters = dimension_variables()
    event_variable(variables, filters)
    property_variable(variables, "event_property", "Property", filters)
    scope = where(*filters)
    dash = Dashboard("telemetry-events", "Event Explorer", "Discover event names and top-level property values.", variables)
    dash.panel("Event counts", f"SELECT $__timeInterval_ms(timestamp) AS time, event_name, count() AS events FROM {SOURCE} "
               f"WHERE {scope} GROUP BY time, event_name ORDER BY time, event_name LIMIT 10000", kind="timeseries")
    dash.panel("Discovered property types", "SELECT pair.1 AS property, JSONType(pair.2) AS type, count() AS events FROM "
               f"(SELECT arrayJoin(JSONExtractKeysAndValuesRaw(properties)) AS pair FROM {SOURCE} WHERE {scope}) "
               "GROUP BY property, type ORDER BY events DESC, property LIMIT 150", width=12)
    dash.panel("Selected property values", f"SELECT {property_group('event_property')} AS property_value, count() AS events "
               f"FROM {SOURCE} WHERE {scope} AND {property_selected('event_property')} "
               "GROUP BY property_value ORDER BY events DESC, property_value LIMIT 75", width=12)
    dash.panel("Recent events", "SELECT timestamp, project_id, event_name, event_id, player_id, session_id, run_id, "
               f"version, balance_revision, platform, environment, source, properties FROM {SOURCE} WHERE {scope} "
               "ORDER BY timestamp DESC, event_id LIMIT 150", height=12)
    dash.write()


def numeric():
    variables, filters = dimension_variables()
    event_variable(variables, filters)
    property_variable(variables, "numeric_property", "Numeric property", filters, numeric=True)
    property_variable(variables, "group_property", "Group by property", filters)
    data = numeric_source(filters, "group_property")
    dash = Dashboard("telemetry-numeric", "Numeric Analysis", "Select a numeric property to explore valid samples.", variables)
    dash.panel("Sample quality", f"SELECT count(sample) AS valid, countIf(NOT present) AS missing, "
               f"countIf(present AND isNull(sample)) AS invalid FROM {data}", height=4,
               description="Explicit JSON null, strings, booleans, arrays and objects are invalid numeric samples.")
    dash.panel("Summary statistics",
               f"SELECT minOrNull(sample) AS minimum, maxOrNull(sample) AS maximum, avgOrNull(sample) AS mean, "
               f"quantileExactInclusiveOrNull(0.50)(sample) AS median, stddevPopOrNull(sample) AS population_stddev, "
               f"quantileExactInclusiveOrNull(0.90)(sample) AS p90, quantileExactInclusiveOrNull(0.95)(sample) AS p95, "
               f"quantileExactInclusiveOrNull(0.99)(sample) AS p99 FROM {data}", height=4)
    dash.panel("Numeric values over time",
               f"SELECT $__timeInterval_ms(timestamp) AS time, avgOrNull(sample) AS mean, minOrNull(sample) AS minimum, "
               f"maxOrNull(sample) AS maximum FROM {data} WHERE sample IS NOT NULL GROUP BY time ORDER BY time", kind="timeseries")
    dash.panel("Numeric distribution", histogram(data), width=12)
    dash.panel("Numeric aggregation by property",
               f"SELECT property_group, count(sample) AS samples, avgOrNull(sample) AS mean, quantileExactInclusiveOrNull(0.50)(sample) AS median "
               f"FROM {data} GROUP BY property_group ORDER BY samples DESC, property_group LIMIT 75", width=12)
    dash.write()


def histogram(data, columns=()):
    fields = ", ".join(columns)
    select = f"{fields}, " if fields else ""
    group = f"GROUP BY {fields}" if fields else ""
    return (
        f"SELECT {select}bin.1 AS lower, bin.2 AS upper, bin.3 AS estimated_count FROM "
        f"(SELECT {select}arrayJoin(histogram(20)(assumeNotNull(sample))) AS bin FROM {data} "
        f"WHERE sample IS NOT NULL {group}) ORDER BY {select}lower LIMIT 500"
    )


def outcomes():
    variables, filters = dimension_variables()
    event_variable(variables, filters)
    property_variable(variables, "outcome_property", "Outcome property", filters)
    property_variable(variables, "group_property", "Group by property", filters)
    raw = property_raw("outcome_property")
    valid = f"{property_type('outcome_property')} IN ('String', 'Bool', 'Int64', 'UInt64', 'Double')"
    variables.insert(-1, variable(
        "outcome_value", "Matching value (JSON)",
        f"SELECT {encoded(raw)} AS __value, {raw} AS __text FROM {SOURCE} "
        f"WHERE {where(*filters)} AND {property_selected('outcome_property')} AND {valid} "
        "GROUP BY __text, __value ORDER BY count() DESC, __text LIMIT 150",
    ))
    value = selected("outcome_value")
    matches = f"countIf(is_valid AND observation = unhex(substring({value}, 2)))"
    dash = Dashboard("telemetry-outcomes", "Outcome Analysis", "Select an event, outcome property and typed matching value.", variables)
    dash.panel("Outcome rate by group", f"""
SELECT property_group, count() AS total_observations, countIf(is_valid) AS valid_observations,
    {matches} AS matching, valid_observations - matching AS non_matching,
    100.0 * matching / nullIf(valid_observations, 0) AS outcome_percent,
    total_observations - valid_observations AS missing_or_invalid
FROM (
    SELECT {property_group('group_property')} AS property_group, {raw} AS observation, {valid} AS is_valid
    FROM {SOURCE} WHERE {where(*filters)}
        AND {property_selected('outcome_property')} AND {property_selected('outcome_value')}
) GROUP BY property_group ORDER BY total_observations DESC, property_group LIMIT 150
""".strip(), height=11, description="Matching percentage uses valid scalar observations as the denominator. Missing values, JSON null, arrays and objects are excluded. Matching uses the stored JSON value and type.")
    dash.write()


def timelines():
    variables, filters = dimension_variables()
    for col, label in (("session_id", "Session"), ("run_id", "Run")):
        query = (
            f"SELECT {encoded(col)} AS __value, {col} AS __text FROM {SOURCE} WHERE {where(*filters)} "
            f"AND {col} IS NOT NULL GROUP BY __text, __value ORDER BY max(timestamp) DESC, __text LIMIT 150"
        )
        variables.append(variable(col, label, query))
    dash = Dashboard("telemetry-timeline", "Run and Session Explorer", "Select a session or run to inspect events chronologically.", variables)
    for col, name in (("session_id", "Session"), ("run_id", "Run")):
        dash.panel(f"{name} timeline",
                   f"SELECT timestamp, dateDiff('millisecond', min(timestamp) OVER (PARTITION BY project_id, {col}), timestamp) AS elapsed_ms, "
                   f"project_id, {col}, event_name, player_id, version, balance_revision, platform, environment, source, properties "
                   f"FROM {SOURCE} WHERE {where(*filters, col)} AND {property_selected(col)} "
                   "ORDER BY timestamp, event_id LIMIT 1000", height=10,
                   description="Elapsed time is measured from the first selected event in each project in the chosen time range.")
    dash.write()


def revisions():
    variables, filters = dimension_variables(multi=("version", "balance_revision"))
    event_variable(variables, filters)
    property_variable(variables, "numeric_property", "Numeric property", filters, numeric=True)
    property_variable(variables, "group_property", "Group by property", filters)
    scope = where(*filters)
    data = numeric_source(filters, "group_property")
    dash = Dashboard("telemetry-revisions", "Revision Comparison", "Compare event volume and numeric samples across versions and revisions.", variables)
    dash.panel("Volume by version and revision",
               f"SELECT version, balance_revision, count() AS events FROM {SOURCE} WHERE {scope} "
               "GROUP BY version, balance_revision ORDER BY events DESC LIMIT 150", height=6,
               description="Event totals describe exposure. Compare sample sizes and collection coverage before interpreting changes.")
    dash.panel("Numeric comparison",
               f"SELECT version, balance_revision, count(sample) AS samples, avgOrNull(sample) AS mean, "
               f"quantileExactInclusiveOrNull(0.50)(sample) AS median, quantileExactInclusiveOrNull(0.90)(sample) AS p90, "
               f"quantileExactInclusiveOrNull(0.95)(sample) AS p95, quantileExactInclusiveOrNull(0.99)(sample) AS p99 FROM {data} "
               "GROUP BY version, balance_revision ORDER BY samples DESC LIMIT 150", height=7)
    dash.panel("Distributions by revision", histogram(data, ("version", "balance_revision")), width=12)
    dash.panel("Grouped numeric comparison",
               f"SELECT version, balance_revision, property_group, count(sample) AS samples, avgOrNull(sample) AS mean, "
               f"quantileExactInclusiveOrNull(0.50)(sample) AS median FROM {data} GROUP BY version, balance_revision, property_group "
               "ORDER BY samples DESC LIMIT 150", width=12)
    dash.write()


if __name__ == "__main__":
    for build in (overview, events, numeric, outcomes, timelines, revisions):
        build()
