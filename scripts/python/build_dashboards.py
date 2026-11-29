#!/usr/bin/env python3
"""Generate the Grafana dashboards for obs-lab.

Dashboards are code. Hand-written Grafana JSON drifts within a week: panel
ids collide, two panels disagree on what "error rate" means, and nobody can
review a 4000-line diff. Generating them from one file means the definition of
a golden signal exists exactly once, and `git diff` on this script is
readable.

    python scripts/python/build_dashboards.py

writes infra/grafana/dashboards/*.json, which Grafana provisioning picks up
within 20 seconds -- no restart needed.

Design rules applied throughout (and worth being able to defend):
  * One y-axis per panel. Never two scales on one chart: it makes any
    relationship you think you see an artifact of the scaling.
  * Status colors (green/amber/red) are reserved for thresholds -- state --
    and never used to tell one series from another.
  * Health, readiness, metrics and chaos routes are excluded from traffic and
    latency panels. Probes run every 15s on every service; left in, they
    dominate the request rate and flatten the latency percentiles of the
    endpoints users actually touch.
  * Rate windows are [5m] over a 15s scrape. Narrower windows look responsive
    and are mostly noise.
  * Latency distribution uses a heatmap with a single-hue scale. A rainbow
    scale implies an ordering the data does not have.
"""
import json
import os
import pathlib

DS = {"type": "prometheus", "uid": "obs-prometheus"}
OUT = pathlib.Path(__file__).resolve().parents[2] / "infra" / "grafana" / "dashboards"

# Request routes that are infrastructure noise, not user traffic.
NOISE = r'route!~"/metrics|/health|/ready|/chaos|/chaos/.*"'

_panel_id = {"n": 0}


def pid() -> int:
    _panel_id["n"] += 1
    return _panel_id["n"]


def target(expr: str, legend: str = "", instant: bool = False, fmt: str = "time_series",
           ref: str = "A", interval: str = "") -> dict:
    t = {
        "datasource": DS,
        "editorMode": "code",
        "expr": expr,
        "legendFormat": legend or "{{service}}",
        "range": not instant,
        "instant": instant,
        "refId": ref,
        "format": fmt,
    }
    if interval:
        t["interval"] = interval
    return t


def targets(*specs) -> list:
    """specs are (expr, legend) pairs; refIds are assigned A, B, C..."""
    out = []
    for i, spec in enumerate(specs):
        expr, legend = spec[0], spec[1]
        instant = spec[2] if len(spec) > 2 else False
        out.append(target(expr, legend, instant=instant, ref=chr(ord("A") + i)))
    return out


def grid(x: int, y: int, w: int, h: int) -> dict:
    return {"x": x, "y": y, "w": w, "h": h}


def thresholds(steps: list, base: str = "green") -> dict:
    """steps is [(value, color), ...]. Reserved status colors only."""
    out = [{"color": base, "value": None}]
    for value, color in steps:
        out.append({"color": color, "value": value})
    return {"mode": "absolute", "steps": out}


def timeseries(title: str, tgts: list, unit: str = "short", gp: dict = None,
               desc: str = "", stack: bool = False, legend_mode: str = "table",
               calcs: list = None, minval=None, maxval=None, fill: int = 8,
               thresh: dict = None, width: int = 2) -> dict:
    """Change over time. One axis, thin lines, recessive grid, legend present."""
    return {
        "id": pid(),
        "type": "timeseries",
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": gp or grid(0, 0, 12, 8),
        "targets": tgts,
        "options": {
            "legend": {
                "displayMode": legend_mode,
                "placement": "bottom",
                "showLegend": True,
                "calcs": calcs if calcs is not None else ["mean", "max"],
            },
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "min": minval,
                "max": maxval,
                "custom": {
                    "lineWidth": width,
                    "fillOpacity": fill if stack else 0,
                    "showPoints": "never",
                    "spanNulls": False,
                    "stacking": {"mode": "normal" if stack else "none"},
                    "axisGridShow": True,
                    "gradientMode": "none",
                    "thresholdsStyle": {"mode": "dashed" if thresh else "off"},
                },
                "thresholds": thresh or {"mode": "absolute", "steps": [{"color": "green", "value": None}]},
            },
            "overrides": [],
        },
    }


def stat(title: str, tgts: list, unit: str = "short", gp: dict = None,
         desc: str = "", thresh: dict = None, decimals: int = None,
         text_mode: str = "auto", graph: str = "none", mappings: list = None) -> dict:
    """A headline number. No plot behind it unless it genuinely adds context."""
    return {
        "id": pid(),
        "type": "stat",
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": gp or grid(0, 0, 4, 4),
        "targets": tgts,
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "orientation": "auto",
            "textMode": text_mode,
            "colorMode": "value",
            "graphMode": graph,
            "justifyMode": "auto",
        },
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "decimals": decimals,
                "mappings": mappings or [],
                "thresholds": thresh or {"mode": "absolute", "steps": [{"color": "text", "value": None}]},
                "color": {"mode": "thresholds"},
            },
            "overrides": [],
        },
    }


def bargauge(title: str, tgts: list, unit: str = "short", gp: dict = None,
             desc: str = "", thresh: dict = None, maxval=None) -> dict:
    """Comparison across a handful of named things. Horizontal, sorted by Grafana."""
    return {
        "id": pid(),
        "type": "bargauge",
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": gp or grid(0, 0, 8, 8),
        "targets": tgts,
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "orientation": "horizontal",
            "displayMode": "gradient",
            "showUnfilled": True,
            "minVizWidth": 8,
            "minVizHeight": 10,
            "valueMode": "color",
        },
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "max": maxval,
                "min": 0,
                "thresholds": thresh or {"mode": "absolute", "steps": [{"color": "blue", "value": None}]},
                "color": {"mode": "thresholds"},
            },
            "overrides": [],
        },
    }


def heatmap(title: str, expr: str, gp: dict = None, desc: str = "",
            unit: str = "s", scheme: str = "Blues") -> dict:
    """Latency distribution. Single-hue scale: magnitude has one direction."""
    return {
        "id": pid(),
        "type": "heatmap",
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": gp or grid(0, 0, 12, 8),
        "targets": [{
            "datasource": DS, "editorMode": "code", "expr": expr,
            "format": "heatmap", "legendFormat": "{{le}}", "range": True, "refId": "A",
        }],
        "options": {
            "calculate": False,
            "color": {"mode": "scheme", "scheme": scheme, "steps": 32,
                      "reverse": False, "exponent": 0.5, "fill": "dark-orange"},
            "cellGap": 2,
            "yAxis": {"unit": unit, "axisPlacement": "left"},
            "legend": {"show": True},
            "tooltip": {"mode": "single", "yHistogram": True, "showColorScale": True},
            "exemplars": {"color": "rgba(255,0,255,0.7)"},
            "filterValues": {"le": 1e-9},
            "rowsFrame": {"layout": "auto"},
        },
        "fieldConfig": {"defaults": {"custom": {"hideFrom": {"tooltip": False, "viz": False, "legend": False}}},
                        "overrides": []},
    }


def table(title: str, tgts: list, gp: dict = None, desc: str = "",
          overrides: list = None, sort_by: str = None, desc_sort: bool = True) -> dict:
    return {
        "id": pid(),
        "type": "table",
        "title": title,
        "description": desc,
        "datasource": DS,
        "gridPos": gp or grid(0, 0, 12, 8),
        "targets": tgts,
        "transformations": [
            {"id": "organize", "options": {"excludeByName": {"Time": True, "__name__": True,
                                                             "job": True, "cluster": True, "env": True}}}
        ],
        "options": {
            "showHeader": True,
            "cellHeight": "sm",
            "footer": {"show": False, "reducer": ["sum"], "countRows": False, "fields": ""},
            "sortBy": ([{"displayName": sort_by, "desc": desc_sort}] if sort_by else []),
        },
        "fieldConfig": {
            "defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"},
                                    "inspect": False, "filterable": True}},
            "overrides": overrides or [],
        },
    }


def row(title: str, y: int, collapsed: bool = False) -> dict:
    return {
        "id": pid(), "type": "row", "title": title, "collapsed": collapsed,
        "gridPos": grid(0, y, 24, 1), "panels": [],
    }


def text(title: str, content: str, gp: dict) -> dict:
    return {
        "id": pid(), "type": "text", "title": title, "gridPos": gp,
        "options": {"mode": "markdown", "content": content},
    }


def dashboard(uid: str, title: str, panels: list, desc: str = "",
              tags: list = None, templating: list = None,
              refresh: str = "30s", time_from: str = "now-1h") -> dict:
    return {
        "uid": uid,
        "title": title,
        "description": desc,
        "tags": ["obs-lab"] + (tags or []),
        "timezone": "browser",
        "editable": True,
        "schemaVersion": 39,
        "version": 1,
        "refresh": refresh,
        "time": {"from": time_from, "to": "now"},
        "timepicker": {"refresh_intervals": ["10s", "30s", "1m", "5m", "15m"]},
        "templating": {"list": templating or []},
        "annotations": {"list": [{
            "builtIn": 1, "type": "dashboard", "name": "Annotations & Alerts",
            "datasource": {"type": "grafana", "uid": "-- Grafana --"},
            "enable": True, "hide": True, "iconColor": "rgba(0, 211, 255, 1)",
        }]},
        "panels": panels,
    }


def write(name: str, dash: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(json.dumps(dash, indent=2) + "\n", encoding="utf-8")
    print(f"  {name:<34} {len([p for p in dash['panels'] if p['type'] != 'row']):>2} panels")


# ---------------------------------------------------------------- variables
def var_query(name: str, query: str, label: str = None, multi: bool = True,
              all_value: bool = True, regex: str = "") -> dict:
    return {
        "name": name, "label": label or name.title(), "type": "query",
        "datasource": DS, "query": query, "refresh": 2, "sort": 1,
        "multi": multi, "includeAll": all_value,
        "current": {"selected": True, "text": "All" if all_value else "", "value": "$__all" if all_value else ""},
        "regex": regex, "definition": query, "hide": 0,
    }


# ==========================================================================
# 1. Service overview -- the golden signals, all services at once
# ==========================================================================
def build_overview() -> dict:
    N = "{" + NOISE + "}"
    req = "sum(rate(http_requests_total" + N + "[5m]))"
    err = 'sum(rate(http_requests_total{status=~"5..",' + NOISE + "}[5m]))"
    req_by = "sum by (service) (rate(http_requests_total" + N + "[5m]))"
    err_by = 'sum by (service) (rate(http_requests_total{status=~"5..",' + NOISE + "}[5m]))"
    lat_b = "sum by (le, service) (rate(http_request_duration_seconds_bucket" + N + "[5m]))"
    size_b = "sum by (le, service) (rate(http_response_size_bytes_bucket" + N + "[5m]))"

    p = []

    # ---- headline tiles. A number you check, not a chart you read.
    p.append(stat(
        "Services ready", targets(("sum(app_ready)", "ready")),
        gp=grid(0, 0, 4, 4), desc="Sum of app_ready across all 12 services. Anything below 12 needs a look.",
        thresh=thresholds([(10, "orange"), (12, "green")], base="red"),
    ))
    p.append(stat(
        "Request rate", targets((req, "req/s")), unit="reqps", decimals=1,
        gp=grid(4, 0, 4, 4), graph="area",
        desc="User-facing traffic only. /health, /ready, /metrics and /chaos are excluded -- probes run every 15s on every service and would otherwise be most of this number.",
    ))
    p.append(stat(
        "Error rate", targets((err + " / " + req, "5xx share")), unit="percentunit",
        decimals=2, gp=grid(8, 0, 4, 4), graph="area",
        desc="5xx as a share of requests. A ratio, not a count: 50 errors means nothing until you know whether it was out of 100 requests or 100,000.",
        thresh=thresholds([(0.01, "yellow"), (0.05, "red")]),
    ))
    p.append(stat(
        "p95 latency", targets(("histogram_quantile(0.95, " + lat_b + ")", "p95")),
        unit="s", decimals=3, gp=grid(12, 0, 4, 4), graph="area",
        desc="95th percentile across all services. Averages hide the tail; the tail is what users feel.",
        thresh=thresholds([(0.5, "yellow"), (2, "red")]),
    ))
    p.append(stat(
        "p95 response size", targets(("histogram_quantile(0.95, " + size_b + ")", "p95")),
        unit="decbytes", decimals=1, gp=grid(16, 0, 4, 4), graph="area",
        desc="The signal almost nobody graphs, and the one that explains a slow screen with idle CPU and a healthy database. Above a megabyte, ask what is missing a LIMIT.",
        thresh=thresholds([(1e6, "yellow"), (1e7, "red")]),
    ))
    p.append(stat(
        "Injected faults", targets(("sum(chaos_fault_active)", "active")),
        gp=grid(20, 0, 4, 4),
        desc="Lab-only. Non-zero means something is broken on purpose -- check here before investigating.",
        thresh=thresholds([(1, "purple")], base="text"),
    ))

    # ---- traffic and errors
    p.append(row("Traffic and errors", 4))
    p.append(timeseries(
        "Request rate by service", targets((req_by, "{{service}}")), unit="reqps",
        gp=grid(0, 5, 12, 8),
        desc="Where the traffic is. A sudden drop to zero on one service is as interesting as a spike.",
    ))
    p.append(timeseries(
        "Error rate by service",
        targets((err_by + " / " + req_by, "{{service}}")),
        unit="percentunit", gp=grid(12, 5, 12, 8), minval=0,
        thresh=thresholds([(0.01, "yellow"), (0.05, "red")]),
        desc="Per-service 5xx ratio. The dashed lines are the alert thresholds, so you can see how close to firing you are.",
    ))

    # ---- latency
    p.append(row("Latency", 13))
    p.append(timeseries(
        "p95 latency by service",
        targets(("histogram_quantile(0.95, " + lat_b + ")", "{{service}}")),
        unit="s", gp=grid(0, 14, 12, 8), minval=0,
        thresh=thresholds([(0.5, "yellow"), (2, "red")]),
        desc="One line per service. Compare shapes: a step change points at a deploy or a config change, a slow ramp at a resource leak.",
    ))
    p.append(heatmap(
        "Latency distribution, all services",
        "sum by (le) (rate(http_request_duration_seconds_bucket" + N + "[5m]))",
        gp=grid(12, 14, 12, 8),
        desc="The whole distribution instead of one percentile. Two bands here means two populations -- usually cache hits and cache misses, or a fast path and a slow path.",
    ))

    # ---- the payload signal
    p.append(row("Response size -- the oversized payload signal", 22))
    p.append(timeseries(
        "p95 response size by service",
        targets(("histogram_quantile(0.95, " + size_b + ")", "{{service}}")),
        unit="decbytes", gp=grid(0, 23, 12, 8), minval=0,
        thresh=thresholds([(1e6, "yellow"), (1e7, "red")]),
        desc="Run the oversized-payload scenario and watch orders cross the red line while CPU stays flat. That gap between 'slow' and 'busy' is the entire diagnosis.",
    ))
    p.append(bargauge(
        "p95 response size by route",
        targets(("topk(10, histogram_quantile(0.95, sum by (le, service, route) (rate(http_response_size_bytes_bucket"
                 + N + "[5m]))))", "{{service}} {{route}}")),
        unit="decbytes", gp=grid(12, 23, 12, 8),
        thresh=thresholds([(1e6, "yellow"), (1e7, "red")]),
        desc="Which endpoint is fat. This is the panel that names the culprit route, not just the service.",
    ))

    # ---- saturation
    p.append(row("Saturation", 31))
    p.append(timeseries(
        "Requests in flight", targets(("http_requests_inflight", "{{service}}")),
        gp=grid(0, 32, 8, 7), minval=0,
        desc="Concurrency. Latency plus flat throughput plus rising in-flight means a queue somewhere -- the fourth golden signal.",
    ))
    p.append(timeseries(
        "DB pool utilisation",
        targets(("db_pool_connections_in_use / db_pool_connections_max", "{{service}}")),
        unit="percentunit", gp=grid(8, 32, 8, 7), minval=0, maxval=1,
        thresh=thresholds([(0.8, "yellow"), (1, "red")]),
        desc="At 100% requests are waiting for a connection, not for the database. CPU idle, DB idle, app slow: this is where to look.",
    ))
    p.append(timeseries(
        "Readiness", targets(("app_ready", "{{service}}")),
        gp=grid(16, 32, 8, 7), minval=0, maxval=1, fill=0,
        desc="0 means the service asked to be taken out of the load balancer. It is still alive -- that distinction decides whether you restart it or fix its dependency.",
    ))

    # ---- detail
    p.append(row("Detail", 39))
    p.append(table(
        "5xx by service and route, last hour",
        targets(('topk(20, sum by (service, route, status) (increase(http_requests_total{status=~"5..",'
                 + NOISE + "}[1h])))", "", True)),
        gp=grid(0, 40, 12, 8), sort_by="Value",
        desc="Counts, not rates -- for writing the incident timeline.",
    ))
    p.append(timeseries(
        "Dependency errors",
        targets(("sum by (service, dependency) (rate(dependency_errors_total[5m]))",
                 "{{service}} -> {{dependency}}")),
        gp=grid(12, 40, 12, 8), minval=0,
        desc="Failures on the way out, labelled by who was called. Turns 'payments is broken' into 'payments cannot reach inventory'.",
    ))

    return dashboard(
        "obs-overview", "1. Service Overview (golden signals)", p,
        desc="Traffic, errors, latency and saturation for all 12 services, plus response size. Start every investigation here.",
        tags=["overview", "golden-signals"],
    )


# ==========================================================================
# 2. Service drilldown -- one service at a time, templated
# ==========================================================================
def build_drilldown() -> dict:
    S = 'service="$service"'
    N = "{" + S + "," + NOISE + "}"
    CL = 'container_label_com_docker_compose_service="$service"'
    LAT = "sum by (le) (rate(http_request_duration_seconds_bucket" + N + "[5m]))"
    SIZE = "sum by (le) (rate(http_response_size_bytes_bucket" + N + "[5m]))"

    p = []
    p.append(stat(
        "Ready", targets(("app_ready{" + S + "}", "ready")), gp=grid(0, 0, 3, 4),
        mappings=[{"type": "value", "options": {
            "0": {"text": "NOT READY", "color": "red", "index": 0},
            "1": {"text": "READY", "color": "green", "index": 1}}}],
        thresh=thresholds([(1, "green")], base="red"), text_mode="value",
        desc="Readiness, not liveness. NOT READY means it asked to leave the load balancer, not that it died.",
    ))
    p.append(stat(
        "Uptime", targets(("time() - app_start_time_seconds{" + S + "}", "uptime")),
        unit="s", gp=grid(3, 0, 3, 4), decimals=0,
        desc="Seconds since this process started. A number that keeps resetting is a crash loop.",
        thresh=thresholds([(300, "green")], base="orange"),
    ))
    p.append(stat(
        "Version", targets(("app_build_info{" + S + "}", "{{version}}")),
        gp=grid(6, 0, 3, 4), text_mode="name",
        desc="From app_build_info. During an incident the first question is always 'did it change?'",
    ))
    p.append(stat(
        "Request rate", targets(("sum(rate(http_requests_total" + N + "[5m]))", "req/s")),
        unit="reqps", decimals=2, gp=grid(9, 0, 3, 4), graph="area",
    ))
    p.append(stat(
        "Error rate",
        targets(('sum(rate(http_requests_total{' + S + ',status=~"5..",' + NOISE + "}[5m]))"
                 " / sum(rate(http_requests_total" + N + "[5m]))", "5xx share")),
        unit="percentunit", decimals=2, gp=grid(12, 0, 3, 4), graph="area",
        thresh=thresholds([(0.01, "yellow"), (0.05, "red")]),
    ))
    p.append(stat(
        "p95 latency", targets(("histogram_quantile(0.95, " + LAT + ")", "p95")),
        unit="s", decimals=3, gp=grid(15, 0, 3, 4), graph="area",
        thresh=thresholds([(0.5, "yellow"), (2, "red")]),
    ))
    p.append(stat(
        "p95 response size", targets(("histogram_quantile(0.95, " + SIZE + ")", "p95")),
        unit="decbytes", decimals=1, gp=grid(18, 0, 3, 4), graph="area",
        thresh=thresholds([(1e6, "yellow"), (1e7, "red")]),
    ))
    p.append(stat(
        "Faults injected", targets(("sum(chaos_fault_active{" + S + "})", "active")),
        gp=grid(21, 0, 3, 4), thresh=thresholds([(1, "purple")], base="text"),
    ))
    return _drilldown_body(p, S, N, CL, LAT)


def _drilldown_body(p: list, S: str, N: str, CL: str, LAT: str) -> dict:
    p.append(row("HTTP", 4))
    p.append(timeseries(
        "Requests by status",
        targets(("sum by (status) (rate(http_requests_total" + N + "[5m]))", "{{status}}")),
        unit="reqps", gp=grid(0, 5, 12, 8), stack=True, fill=70, minval=0,
        desc="Stacked, so total traffic and its composition are one picture. 5xx shows up as a band instead of something you have to hunt for.",
    ))
    p.append(timeseries(
        "Latency percentiles",
        targets(("histogram_quantile(0.50, " + LAT + ")", "p50"),
                ("histogram_quantile(0.90, " + LAT + ")", "p90"),
                ("histogram_quantile(0.95, " + LAT + ")", "p95"),
                ("histogram_quantile(0.99, " + LAT + ")", "p99")),
        unit="s", gp=grid(12, 5, 12, 8), minval=0,
        desc="p50 flat while p99 climbs means a subset of requests is slow -- one route, one tenant, one cold cache. p50 climbing too means everything is slow.",
    ))
    p.append(timeseries(
        "Request rate by route",
        targets(("sum by (route) (rate(http_requests_total" + N + "[5m]))", "{{route}}")),
        unit="reqps", gp=grid(0, 13, 8, 8), minval=0,
    ))
    p.append(timeseries(
        "p95 latency by route",
        targets(("histogram_quantile(0.95, sum by (le, route) "
                 "(rate(http_request_duration_seconds_bucket" + N + "[5m])))", "{{route}}")),
        unit="s", gp=grid(8, 13, 8, 8), minval=0,
        desc="Narrows a slow service down to a slow endpoint.",
    ))
    p.append(timeseries(
        "p95 response size by route",
        targets(("histogram_quantile(0.95, sum by (le, route) "
                 "(rate(http_response_size_bytes_bucket" + N + "[5m])))", "{{route}}")),
        unit="decbytes", gp=grid(16, 13, 8, 8), minval=0,
        thresh=thresholds([(1e6, "yellow"), (1e7, "red")]),
    ))

    p.append(row("Dependencies", 21))
    p.append(timeseries(
        "p95 dependency latency",
        targets(("histogram_quantile(0.95, sum by (le, dependency, operation) "
                 "(rate(dependency_request_duration_seconds_bucket{" + S + "}[5m])))",
                 "{{dependency}} / {{operation}}")),
        unit="s", gp=grid(0, 22, 12, 8), minval=0,
        desc="Time spent waiting on someone else, per call. If this accounts for the request latency, the problem is not in this service.",
    ))
    p.append(timeseries(
        "Dependency errors",
        targets(("sum by (dependency, operation) (rate(dependency_errors_total{" + S + "}[5m]))",
                 "{{dependency}} / {{operation}}")),
        gp=grid(12, 22, 12, 8), minval=0,
    ))
    p.append(timeseries(
        "DB pool",
        targets(("db_pool_connections_in_use{" + S + "}", "in use"),
                ("db_pool_connections_max{" + S + "}", "max")),
        gp=grid(0, 30, 8, 7), minval=0, legend_mode="list",
        desc="Both series are connection counts, so one axis is honest here. In-use pinned at max is pool exhaustion: the app is slow while CPU and the database are idle.",
    ))
    p.append(timeseries(
        "Requests in flight", targets(("http_requests_inflight{" + S + "}", "in flight")),
        gp=grid(8, 30, 8, 7), minval=0, legend_mode="list",
    ))
    p.append(table(
        "Active faults", targets(("chaos_fault_active{" + S + "} > 0", "{{fault}}", True)),
        gp=grid(16, 30, 8, 7), desc="What is broken on purpose right now.",
    ))

    p.append(row("Container", 37))
    p.append(timeseries(
        "CPU", targets(("docker_container_cpu_cores{" + S + "}", "cores")),
        gp=grid(0, 38, 8, 7), minval=0, legend_mode="list",
        desc="Cores used. 1.0 means one full core, not 100% of the host.",
    ))
    p.append(timeseries(
        "Memory",
        targets(("docker_container_memory_bytes{" + S + "}", "working set"),
                ("docker_container_memory_limit_bytes{" + S + "} > 0", "limit")),
        unit="bytes", gp=grid(8, 38, 8, 7), minval=0, legend_mode="list",
        desc="Working set against the limit. A steady climb toward the limit is the memory-leak scenario; the container is OOM killed where the two meet.",
    ))
    p.append(timeseries(
        "Restarts and health",
        targets(('sum by (result) (increase(watchdog_restarts_total{target="$service"}[1h]))',
                 "watchdog restarts/h {{result}}"),
                ("docker_container_restart_count{" + S + "}", "docker restart count"),
                ("docker_container_health{" + S + "}", "docker health")),
        gp=grid(16, 38, 8, 7), minval=0, legend_mode="list",
        desc="If the watchdog count and Docker's count disagree, something else is killing the process -- an OOM kill, or Docker's own healthcheck. Health is 1 healthy, 0.5 starting, 0 unhealthy.",
    ))

    return dashboard(
        "obs-drilldown", "2. Service Drilldown", p,
        desc="Everything about one service: HTTP, dependencies, pool, container. Pick the service at the top.",
        tags=["service"],
        templating=[var_query("service", "label_values(app_build_info, service)",
                              label="Service", multi=False, all_value=False)],
    )


# ==========================================================================
# 3. Infrastructure -- host and containers
# ==========================================================================
FS = 'fstype!~"tmpfs|overlay|squashfs|ramfs"'
CSVC = "container_label_com_docker_compose_service"


def build_infra() -> dict:
    p = []
    p.append(stat(
        "CPU used", targets(('1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))', "cpu")),
        unit="percentunit", decimals=1, gp=grid(0, 0, 4, 4), graph="area",
        thresh=thresholds([(0.8, "yellow"), (0.95, "red")]),
        desc="One minus idle, averaged across cores -- the same number as 100 minus the idle column in top.",
    ))
    p.append(stat(
        "Load, 1m", targets(("node_load1", "load1")), decimals=2, gp=grid(4, 0, 4, 4), graph="area",
        desc="Runnable plus uninterruptible tasks. Compare it to the core count. On Linux I/O wait counts here, which is why high load with low CPU means a storage problem.",
    ))
    p.append(stat(
        "Memory used",
        targets(("1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)", "mem")),
        unit="percentunit", decimals=1, gp=grid(8, 0, 4, 4), graph="area",
        thresh=thresholds([(0.85, "yellow"), (0.95, "red")]),
        desc="Built on MemAvailable, not MemFree. MemFree looks alarming on a healthy Linux box because the kernel spends spare RAM on page cache.",
    ))
    p.append(stat(
        "Disk used, root",
        targets(('1 - (node_filesystem_avail_bytes{mountpoint="/host",' + FS
                 + '} / node_filesystem_size_bytes{mountpoint="/host",' + FS + "})", "disk")),
        unit="percentunit", decimals=1, gp=grid(12, 0, 4, 4), graph="area",
        thresh=thresholds([(0.8, "yellow"), (0.9, "red")]),
    ))
    p.append(stat(
        "Containers running", targets(("sum(docker_container_running)", "containers")),
        gp=grid(16, 0, 4, 4), decimals=0,
    ))
    p.append(stat(
        "Container restarts, 1h",
        targets(("sum(increase(docker_container_restart_count[1h]))", "restarts")),
        gp=grid(20, 0, 4, 4), decimals=0,
        thresh=thresholds([(1, "yellow"), (5, "red")]),
        desc="Any value here deserves a question. A climbing value is a crash loop.",
    ))

    p.append(row("Host", 4))
    p.append(timeseries(
        "CPU by mode",
        targets(('sum by (mode) (rate(node_cpu_seconds_total{mode!="idle"}[5m])) '
                 "/ on() group_left() count(count by (cpu) (node_cpu_seconds_total))", "{{mode}}")),
        unit="percentunit", gp=grid(0, 5, 8, 8), stack=True, fill=70, minval=0,
        desc="The mode breakdown is the diagnosis. user is application code; system is syscalls, usually network or disk; iowait is waiting on storage; steal is the hypervisor taking your slice.",
    ))
    p.append(timeseries(
        "Memory",
        targets(("node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes", "used"),
                ("node_memory_Cached_bytes", "page cache"),
                ("node_memory_MemAvailable_bytes", "available")),
        unit="bytes", gp=grid(8, 5, 8, 8), minval=0, legend_mode="list",
        desc="All three are byte counts, so a single axis is honest. Page cache growing while available stays flat is normal.",
    ))
    p.append(timeseries(
        "Load average",
        targets(("node_load1", "1m"), ("node_load5", "5m"), ("node_load15", "15m")),
        gp=grid(16, 5, 8, 8), minval=0, legend_mode="list",
        desc="1m above 15m means the pressure is new; the reverse means it is clearing.",
    ))
    return _infra_body(p)


def _infra_body(p: list) -> dict:
    p.append(row("Disk and network", 13))
    p.append(timeseries(
        "Filesystem used",
        targets(("1 - (node_filesystem_avail_bytes{" + FS + "} / node_filesystem_size_bytes{" + FS + "})",
                 "{{mountpoint}}")),
        unit="percentunit", gp=grid(0, 14, 8, 8), minval=0, maxval=1,
        thresh=thresholds([(0.8, "yellow"), (0.9, "red")]),
    ))
    p.append(timeseries(
        "Hours until a filesystem is full",
        targets(("node_filesystem_avail_bytes{" + FS + "} / "
                 "clamp_min(-deriv(node_filesystem_avail_bytes{" + FS + "}[6h]), 1) / 3600",
                 "{{mountpoint}}")),
        unit="h", gp=grid(8, 14, 8, 8), minval=0,
        thresh=thresholds([(4, "red"), (24, "yellow")], base="green"),
        desc="Rate of change instead of a static threshold. A disk at 60% and falling fast is a worse problem than one parked at 85% for a year. This is the shape a capacity alert should have.",
    ))
    p.append(timeseries(
        "Network throughput",
        targets(('sum by (device) (rate(node_network_receive_bytes_total{device!~"lo|veth.*"}[5m]))',
                 "rx {{device}}"),
                ('sum by (device) (rate(node_network_transmit_bytes_total{device!~"lo|veth.*"}[5m]))',
                 "tx {{device}}")),
        unit="Bps", gp=grid(16, 14, 8, 8), minval=0,
    ))

    p.append(row("Containers", 22))
    p.append(timeseries(
        "CPU by container",
        targets(("sum by (service) (docker_container_cpu_cores)", "{{service}}")),
        gp=grid(0, 23, 12, 9), minval=0,
        desc="Cores per container. Run the cpu-saturation scenario and watch one container take the host with it: the noisy-neighbour case for CPU limits.",
    ))
    p.append(timeseries(
        "Memory by container",
        targets(("sum by (service) (docker_container_memory_bytes)", "{{service}}")),
        unit="bytes", gp=grid(12, 23, 12, 9), minval=0,
        desc="Working set is what the OOM killer reads. The memory-leak scenario appears here as one line walking steadily upward until the container disappears.",
    ))
    p.append(bargauge(
        "Memory against limit",
        targets(("sum by (service) (docker_container_memory_bytes) / "
                 "sum by (service) (docker_container_memory_limit_bytes > 0)",
                 "{{service}}")),
        unit="percentunit", gp=grid(0, 32, 12, 9), maxval=1,
        thresh=thresholds([(0.8, "yellow"), (0.95, "red")]),
        desc="How close each container is to being killed. Only containers with an explicit mem_limit appear here -- an unset limit is the whole host and means nothing.",
    ))
    p.append(text("The command behind each panel", _INFRA_CHEATSHEET, grid(12, 32, 12, 9)))

    return dashboard(
        "obs-infra", "3. Infrastructure (host and containers)", p,
        desc="Host CPU, memory, disk and network from node-exporter; per-container usage from cAdvisor.",
        tags=["infra", "linux"],
    )


_INFRA_CHEATSHEET = """
Every graph above has a command behind it. Being able to move between the two
is most of what "Linux troubleshooting" means in practice.

| Panel | On the box |
|---|---|
| CPU used, CPU by mode | `top`, `mpstat 1`, `vmstat 1` |
| Load average | `uptime`, `cat /proc/loadavg` |
| Memory | `free -m`, `cat /proc/meminfo` |
| Filesystem used | `df -h`, then `du -sh /* | sort -h` to find the culprit |
| Hours until full | `df -h` twice, ten minutes apart |
| Network throughput | `sar -n DEV 1`, `ss -s` |
| CPU/memory by container | `docker stats`, `docker top <container>` |
| Container restarts | `docker ps -a`, `docker inspect <c> --format '{{.RestartCount}}'` |

Two that matter and are deliberately not graphed here, because you have to go
and look:

- `iostat -x 1` -- `await` and `%util` say whether iowait is really the disk.
- `ss -tan state time-wait | wc -l` -- socket exhaustion looks like a network
  fault from inside the application and like nothing at all from out here.
"""


# ==========================================================================
# 4. Database and cache
# ==========================================================================
DB = 'datname="obslab"'


def build_database() -> dict:
    p = []
    p.append(stat(
        "Postgres", targets(("pg_up", "up")), gp=grid(0, 0, 3, 4), text_mode="value",
        mappings=[{"type": "value", "options": {"0": {"text": "DOWN", "color": "red", "index": 0},
                                                 "1": {"text": "UP", "color": "green", "index": 1}}}],
        thresh=thresholds([(1, "green")], base="red"),
    ))
    p.append(stat(
        "Connections used",
        targets(("sum(pg_stat_database_numbackends{" + DB + "}) "
                 '/ max(pg_settings_max_connections)', "used")),
        unit="percentunit", decimals=1, gp=grid(3, 0, 3, 4), graph="area",
        thresh=thresholds([(0.7, "yellow"), (0.9, "red")]),
        desc="Running out of connections takes down every service at once, which makes it look like a network outage. max_connections is 100 here on purpose, so it is reachable.",
    ))
    p.append(stat(
        "Blocked sessions", targets(("pg_blocking_blocked_sessions", "blocked")),
        gp=grid(6, 0, 3, 4), decimals=0, graph="area",
        thresh=thresholds([(1, "orange"), (5, "red")]),
        desc="Sessions waiting on a lock someone else holds. This is the single metric that turns the shared-database incident from a mystery into a diagnosis.",
    ))
    p.append(stat(
        "Longest block", targets(("pg_blocking_longest_block_seconds", "seconds")),
        unit="s", decimals=0, gp=grid(9, 0, 3, 4), graph="area",
        thresh=thresholds([(3, "yellow"), (30, "red")]),
        desc="How long the most-stuck session has been waiting. Compare with the application's lock_timeout: anything above it is already an error to a user.",
    ))
    p.append(stat(
        "Buffer cache hit",
        targets(("sum(rate(pg_stat_database_blks_hit{" + DB + "}[5m])) / "
                 "clamp_min(sum(rate(pg_stat_database_blks_hit{" + DB + "}[5m])) + "
                 "sum(rate(pg_stat_database_blks_read{" + DB + "}[5m])), 0.001)", "hit ratio")),
        unit="percentunit", decimals=3, gp=grid(12, 0, 3, 4),
        thresh=thresholds([(0.95, "yellow"), (0.99, "green")], base="red"),
        desc="Reads served from shared_buffers rather than disk. Below about 0.99 on a small working set means a query is scanning something it should be indexing.",
    ))
    p.append(stat(
        "Redis memory",
        targets(("redis_memory_used_bytes / clamp_min(redis_memory_max_bytes, 1)", "used")),
        unit="percentunit", decimals=1, gp=grid(15, 0, 3, 4), graph="area",
        thresh=thresholds([(0.8, "yellow"), (0.95, "red")]),
    ))
    p.append(stat(
        "Redis hit ratio",
        targets(("sum(rate(redis_keyspace_hits_total[5m])) / "
                 "clamp_min(sum(rate(redis_keyspace_hits_total[5m])) + "
                 "sum(rate(redis_keyspace_misses_total[5m])), 0.001)", "hit ratio")),
        unit="percentunit", decimals=2, gp=grid(18, 0, 3, 4),
        thresh=thresholds([(0.8, "yellow"), (0.95, "green")], base="red"),
    ))
    p.append(stat(
        "Longest running query",
        targets(("pg_activity_states_longest_active_seconds", "seconds")),
        unit="s", decimals=0, gp=grid(21, 0, 3, 4), graph="area",
        thresh=thresholds([(10, "yellow"), (60, "red")]),
    ))
    return _database_body(p)


def _database_body(p: list) -> dict:
    p.append(row("Postgres", 4))
    p.append(timeseries(
        "Connections",
        targets(("sum(pg_stat_database_numbackends{" + DB + "})", "in use"),
                ("max(pg_settings_max_connections)", "max_connections")),
        gp=grid(0, 5, 8, 8), minval=0, legend_mode="list",
    ))
    p.append(timeseries(
        "Transactions",
        targets(("sum(rate(pg_stat_database_xact_commit{" + DB + "}[5m]))", "commit/s"),
                ("sum(rate(pg_stat_database_xact_rollback{" + DB + "}[5m]))", "rollback/s")),
        gp=grid(8, 5, 8, 8), minval=0, legend_mode="list",
        desc="A rollback rate that tracks your error rate is the database confirming the application's story.",
    ))
    p.append(timeseries(
        "Session states",
        targets(("pg_activity_states_active", "active"),
                ("pg_activity_states_idle", "idle"),
                ("pg_activity_states_idle_in_transaction", "idle in transaction"),
                ("pg_activity_states_waiting_on_lock", "waiting on lock")),
        gp=grid(16, 5, 8, 8), minval=0, legend_mode="list",
        desc="idle in transaction is the dangerous one: a session that opened a transaction and wandered off keeps its locks and its snapshot, blocking writers and stopping vacuum.",
    ))
    p.append(timeseries(
        "Blocked sessions",
        targets(("pg_blocking_blocked_sessions", "blocked"),
                ("pg_activity_states_waiting_on_lock", "waiting on lock")),
        gp=grid(0, 13, 8, 8), minval=0, legend_mode="list",
        thresh=thresholds([(1, "orange")]),
        desc="Start the shared-db-scheduler scenario and watch this lift off while the orders error rate climbs on dashboard 1. Two graphs, one cause.",
    ))
    p.append(timeseries(
        "Locks held by mode",
        targets(("sum by (mode) (pg_locks_count{" + DB + "})", "{{mode}}")),
        gp=grid(8, 13, 8, 8), minval=0, stack=True, fill=70,
        desc="RowExclusiveLock is ordinary writing. ExclusiveLock and AccessExclusiveLock block other work -- that is what the reporting job takes.",
    ))
    p.append(timeseries(
        "Tuple operations",
        targets(("sum(rate(pg_stat_database_tup_returned{" + DB + "}[5m]))", "returned"),
                ("sum(rate(pg_stat_database_tup_fetched{" + DB + "}[5m]))", "fetched"),
                ("sum(rate(pg_stat_database_tup_inserted{" + DB + "}[5m]))", "inserted"),
                ("sum(rate(pg_stat_database_tup_updated{" + DB + "}[5m]))", "updated")),
        gp=grid(16, 13, 8, 8), minval=0, legend_mode="list",
        desc="returned vastly higher than fetched means sequential scans: the database is reading rows it then throws away. That is a missing index, seen from the outside.",
    ))

    p.append(row("Slow statements, from pg_stat_statements", 21))
    p.append(table(
        "Top statements by mean time",
        targets(("topk(10, pg_statements_top_mean_time_ms)", "{{statement}}", True)),
        gp=grid(0, 22, 12, 9), sort_by="Value",
        desc="Statement shapes, not individual calls -- pg_stat_statements normalises the parameters. Equivalent to: SELECT query, calls, mean_exec_time FROM pg_stat_statements ORDER BY mean_exec_time DESC LIMIT 10;",
    ))
    p.append(table(
        "Top statements by total time",
        targets(("topk(10, pg_statements_top_total_time_ms)", "{{statement}}", True)),
        gp=grid(12, 22, 12, 9), sort_by="Value",
        desc="The more useful ranking of the two. One query taking 5s that runs twice a day matters less than a 50ms query running 10,000 times a minute.",
    ))

    p.append(row("Redis and application cache", 31))
    p.append(timeseries(
        "Redis operations",
        targets(("sum(rate(redis_commands_processed_total[5m]))", "commands/s")),
        gp=grid(0, 32, 6, 8), minval=0, legend_mode="list",
    ))
    p.append(timeseries(
        "Redis memory",
        targets(("redis_memory_used_bytes", "used"),
                ("redis_memory_max_bytes > 0", "maxmemory")),
        unit="bytes", gp=grid(6, 32, 6, 8), minval=0, legend_mode="list",
        desc="maxmemory is 128MB with an LRU policy, so Redis evicts rather than dying. Evictions are a capacity signal, not an error.",
    ))
    p.append(timeseries(
        "Redis clients and evictions",
        targets(("redis_connected_clients", "clients"),
                ("sum(rate(redis_evicted_keys_total[5m]))", "evictions/s")),
        gp=grid(12, 32, 6, 8), minval=0, legend_mode="list",
    ))
    p.append(timeseries(
        "Application cache hit ratio",
        targets(('sum by (service) (rate(cache_operations_total{outcome="hit"}[5m])) / '
                 "clamp_min(sum by (service) (rate(cache_operations_total[5m])), 0.001)",
                 "{{service}}")),
        unit="percentunit", gp=grid(18, 32, 6, 8), minval=0, maxval=1,
        thresh=thresholds([(0.5, "yellow"), (0.8, "green")], base="red"),
        desc="The service's own view of its cache. When Redis dies this falls to zero while the error rate stays flat -- still correct, suddenly slow. Alerting on errors alone misses it entirely.",
    ))

    return dashboard(
        "obs-database", "4. Database and Cache", p,
        desc="Postgres connections, locks, statements and tuple activity; Redis and application-level cache behaviour.",
        tags=["database", "postgres", "redis"],
    )


# ==========================================================================
# 5. SLA engine, scheduled jobs and the operations loop
# ==========================================================================
def build_sla() -> dict:
    p = []
    p.append(stat(
        "Since last SLA scan",
        targets(('time() - job_last_success_timestamp_seconds{job="sla_scan"}', "age")),
        unit="s", decimals=0, gp=grid(0, 0, 4, 4), graph="area",
        thresh=thresholds([(180, "yellow"), (300, "red")]),
        desc="Age of the last successful run. This is how you alert on *absence*: a scheduler that stops produces no errors, no traffic and no logs -- nothing to alert on except silence. The tick is 60s, so anything past 300s is broken.",
    ))
    p.append(stat(
        "SLA breaches, 24h", targets(("sum(increase(sla_breaches_total[24h]))", "breaches")),
        decimals=0, gp=grid(4, 0, 4, 4), graph="area",
        thresh=thresholds([(1, "yellow"), (25, "red")]),
    ))
    p.append(stat(
        "Open breaches now",
        targets(('sum(queue_depth{queue="open_breaches"})', "open")),
        decimals=0, gp=grid(8, 0, 4, 4),
        thresh=thresholds([(1, "yellow"), (10, "red")]),
    ))
    p.append(stat(
        "Email queue depth",
        targets(('sum(queue_depth{service="notifications",queue="email"})', "queued")),
        decimals=0, gp=grid(12, 0, 4, 4), graph="area",
        thresh=thresholds([(5, "yellow"), (50, "red")]),
        desc="A backlog here means the sender worker died. It is the metric that catches a missing alert email before a human notices one never arrived.",
    ))
    p.append(stat(
        "Emails sent, 1h",
        targets(('sum(increase(job_runs_total{job="send_email",result="success"}[1h]))', "sent")),
        decimals=0, gp=grid(16, 0, 4, 4),
    ))
    p.append(stat(
        "Email failures, 1h",
        targets(('sum(increase(job_runs_total{job="send_email",result="failure"}[1h]))', "failed")),
        decimals=0, gp=grid(20, 0, 4, 4),
        thresh=thresholds([(1, "red")], base="green"),
    ))

    p.append(row("Scheduled jobs", 4))
    p.append(timeseries(
        "Time since last success, by job",
        targets(("time() - job_last_success_timestamp_seconds", "{{service}} / {{job}}")),
        unit="s", gp=grid(0, 5, 12, 8), minval=0,
        thresh=thresholds([(300, "yellow"), (900, "red")]),
        desc="The most useful job panel there is. A flat climbing line means that job has stopped running, whatever its logs say.",
    ))
    p.append(timeseries(
        "Job runs by result",
        targets(("sum by (job, result) (rate(job_runs_total[15m]) * 900)", "{{job}} {{result}}")),
        gp=grid(12, 5, 12, 8), minval=0, stack=True, fill=70,
        desc="Runs per 15 minutes. Jobs are rare events, so a short rate window produces a graph of mostly zeroes.",
    ))
    p.append(timeseries(
        "p95 job duration",
        targets(("histogram_quantile(0.95, sum by (le, job) (rate(job_duration_seconds_bucket[30m])))",
                 "{{job}}")),
        unit="s", gp=grid(0, 13, 12, 8), minval=0,
        desc="A job that is getting slower every day hits its own schedule eventually -- two runs overlap, and then they fight each other for locks.",
    ))
    p.append(timeseries(
        "Queue depths",
        targets(("queue_depth", "{{service}} / {{queue}}")),
        gp=grid(12, 13, 12, 8), minval=0,
        desc="Any queue that grows without draining is a worker that has stopped.",
    ))

    p.append(row("SLA engine", 21))
    p.append(timeseries(
        "Breach rate by rule",
        targets(("sum by (rule) (rate(sla_breaches_total[30m]) * 1800)", "{{rule}}")),
        gp=grid(0, 22, 8, 8), minval=0,
        desc="Breaches per 30 minutes, per rule. One rule dominating usually means the threshold is wrong, not that the team got worse.",
    ))
    p.append(timeseries(
        "Breach rate by severity",
        targets(("sum by (severity) (rate(sla_breaches_total[30m]) * 1800)", "{{severity}}")),
        gp=grid(8, 22, 8, 8), minval=0, stack=True, fill=70,
    ))
    p.append(bargauge(
        "Breaches, 24h by rule",
        targets(("sum by (rule) (increase(sla_breaches_total[24h]))", "{{rule}}")),
        gp=grid(16, 22, 8, 8), thresh=thresholds([(10, "yellow"), (50, "red")]),
    ))

    p.append(row("Watchdog -- the operations loop", 30))
    p.append(timeseries(
        "Health probe success by target",
        targets(("watchdog_probe_success", "{{target}}")),
        gp=grid(0, 31, 8, 8), minval=0, maxval=1, fill=0,
        desc="The watchdog's own view. Compare with the blackbox probes on dashboard 6: they check the same thing from different places, and disagreement is itself information.",
    ))
    p.append(timeseries(
        "Consecutive probe failures",
        targets(("watchdog_probe_consecutive_failures > 0", "{{target}}")),
        gp=grid(8, 31, 8, 8), minval=0,
        thresh=thresholds([(3, "red")]),
        desc="The restart threshold is 3. A target that keeps touching 1 or 2 without crossing is flapping -- worth investigating before it becomes an outage.",
    ))
    p.append(timeseries(
        "Restarts performed, per hour",
        targets(("sum by (target, result) (increase(watchdog_restarts_total[1h]))",
                 "{{target}} {{result}}")),
        gp=grid(16, 31, 8, 8), minval=0,
        thresh=thresholds([(1, "orange"), (3, "red")]),
        desc="A restart is a symptom, never a fix. Repeated restarts of the same service mean the watchdog is masking a bug -- that is the conversation this panel exists to start.",
    ))

    return dashboard(
        "obs-sla", "5. SLA Engine, Jobs and Watchdog", p,
        desc="The parts that fail silently: scheduled jobs, the SLA engine, the email queue and the auto-restart watchdog.",
        tags=["sla", "jobs", "watchdog"],
    )


# ==========================================================================
# 6. Availability -- the outside view
# ==========================================================================
def build_availability() -> dict:
    HEALTH = 'job="blackbox-http"'
    READY = 'job="blackbox-ready"'
    p = []
    p.append(stat(
        "Endpoints up",
        targets(('sum(probe_success{' + HEALTH + "})", "up")),
        decimals=0, gp=grid(0, 0, 4, 4),
        thresh=thresholds([(10, "yellow"), (11, "green")], base="red"),
        desc="Black-box: can something actually reach the endpoint. A service can report itself perfectly healthy while DNS, nginx or the network makes it unreachable -- only this notices.",
    ))
    p.append(stat(
        "Availability, 24h",
        targets(("avg(avg_over_time(probe_success{" + HEALTH + "}[24h]))", "uptime")),
        unit="percentunit", decimals=4, gp=grid(4, 0, 4, 4),
        thresh=thresholds([(0.99, "yellow"), (0.999, "green")], base="red"),
        desc="This is where an uptime number should come from: a probe, over a stated window, with a stated definition. If you cannot name the window and the probe, you cannot defend the number.",
    ))
    p.append(stat(
        "Failing probes",
        targets(("count(probe_success{" + HEALTH + "} == 0) or vector(0)", "failing")),
        decimals=0, gp=grid(8, 0, 4, 4),
        thresh=thresholds([(1, "red")], base="green"),
    ))
    p.append(stat(
        "Not ready",
        targets(("count(probe_success{" + READY + "} == 0) or vector(0)", "not ready")),
        decimals=0, gp=grid(12, 0, 4, 4),
        thresh=thresholds([(1, "orange")], base="green"),
        desc="Alive but asking to be taken out of the load balancer. Different problem, different response: fix the dependency, do not restart the service.",
    ))
    p.append(stat(
        "TLS expires in",
        targets(("min(probe_ssl_earliest_cert_expiry) - time()", "days")),
        unit="s", decimals=0, gp=grid(16, 0, 4, 4),
        thresh=thresholds([(604800, "yellow"), (2592000, "green")], base="red"),
        desc="Certificate expiry is the most predictable outage there is, and still one of the most common. 30 days green, 7 days amber.",
    ))
    p.append(stat(
        "p95 probe latency",
        targets(("histogram_quantile(0.95, sum by (le) (rate(probe_duration_seconds_bucket{"
                 + HEALTH + "}[5m]))) or quantile(0.95, probe_duration_seconds{" + HEALTH + "})",
                 "p95")),
        unit="s", decimals=3, gp=grid(20, 0, 4, 4),
        thresh=thresholds([(0.5, "yellow"), (2, "red")]),
    ))

    p.append(row("Health probes", 4))
    p.append(timeseries(
        "Probe success", targets(("probe_success{" + HEALTH + "}", "{{instance}}")),
        gp=grid(0, 5, 12, 9), minval=0, maxval=1, fill=0,
        desc="One line per endpoint, 1 or 0. Gaps are as meaningful as zeroes: a gap means the probe itself did not run.",
    ))
    p.append(timeseries(
        "Probe duration",
        targets(("probe_duration_seconds{" + HEALTH + "}", "{{instance}}")),
        unit="s", gp=grid(12, 5, 12, 9), minval=0,
        desc="Latency measured from outside the service. Compare with the service's own p95: if the probe is slow and the service is not, the time is being lost in between -- proxy, DNS or network.",
    ))
    p.append(timeseries(
        "Readiness probes", targets(("probe_success{" + READY + "}", "{{instance}}")),
        gp=grid(0, 14, 12, 8), minval=0, maxval=1, fill=0,
    ))
    p.append(timeseries(
        "White-box vs black-box",
        targets(("avg(app_ready)", "services reporting ready (white-box)"),
                ("avg(probe_success{" + HEALTH + "})", "endpoints reachable (black-box)")),
        gp=grid(12, 14, 12, 8), minval=0, maxval=1, legend_mode="list",
        desc="Both are fractions, so one axis is honest. When these two diverge the gap is the interesting part: everything reports healthy and nothing is reachable means the problem is the path, not the services.",
    ))

    p.append(row("Nginx edge", 22))
    p.append(timeseries(
        "Requests",
        targets(("rate(nginx_http_requests_total[5m])", "requests/s")),
        unit="reqps", gp=grid(0, 23, 8, 8), minval=0, legend_mode="list",
    ))
    p.append(timeseries(
        "Connections",
        targets(("nginx_connections_active", "active"),
                ("nginx_connections_reading", "reading"),
                ("nginx_connections_writing", "writing"),
                ("nginx_connections_waiting", "waiting")),
        gp=grid(8, 23, 8, 8), minval=0, legend_mode="list",
        desc="writing stuck high means backends are slow to respond. waiting is keep-alive and is normally the largest.",
    ))
    p.append(timeseries(
        "Dropped connections",
        targets(("rate(nginx_connections_accepted[5m]) - rate(nginx_connections_handled[5m])",
                 "dropped/s")),
        gp=grid(16, 23, 8, 8), minval=0, legend_mode="list",
        thresh=thresholds([(0.1, "red")]),
        desc="accepted minus handled. Anything above zero means nginx ran out of worker connections and hung up on real users -- invisible in application metrics, because those requests never arrived.",
    ))

    return dashboard(
        "obs-availability", "6. Availability (black-box and edge)", p,
        desc="The outside view: blackbox probes, TLS expiry and the nginx edge. Pair with dashboard 1, which is the inside view.",
        tags=["availability", "blackbox", "nginx"],
    )


def main() -> None:
    print("writing dashboards to", OUT)
    write("00-service-overview.json", build_overview())
    write("01-service-drilldown.json", build_drilldown())
    write("02-infrastructure.json", build_infra())
    write("03-database-cache.json", build_database())
    write("04-sla-jobs-watchdog.json", build_sla())
    write("05-availability.json", build_availability())
    print("done")


if __name__ == "__main__":
    main()
