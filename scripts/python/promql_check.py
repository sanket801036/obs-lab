#!/usr/bin/env python3
"""Smoke-test the PromQL behind the dashboards.

A Grafana panel that returns nothing looks exactly like a panel showing "all
quiet". That is the worst failure mode in monitoring: you believe you have
coverage you do not have. This script asserts that every query a dashboard
depends on actually returns samples, so a typo in a metric name is a failing
check instead of a silent blind spot.

    python scripts/python/promql_check.py
    python scripts/python/promql_check.py --url http://localhost:9090/prometheus

Exit code is non-zero if any required query is empty, so it drops straight
into CI or a pre-demo check.
"""
import argparse
import json
import sys
import urllib.parse
import urllib.request

# (label, query, required)
# required=False for things that are legitimately empty on an idle, healthy
# lab -- errors, faults, breaches. Those are checked for *validity*, not data.
CHECKS = [
    ("app: request rate",      'sum by (service) (rate(http_requests_total[5m]))', True),
    ("app: latency buckets",   'sum by (le) (rate(http_request_duration_seconds_bucket[5m]))', True),
    ("app: response size",     'histogram_quantile(0.95, sum by (le, service) (rate(http_response_size_bytes_bucket[5m])))', True),
    ("app: readiness",         'app_ready', True),
    ("app: build info",        'app_build_info', True),
    ("app: start time",        'app_start_time_seconds', True),
    ("app: inflight",          'http_requests_inflight', True),
    ("app: db pool",           'db_pool_connections_in_use / db_pool_connections_max', True),
    ("app: dependency latency", 'sum by (service, dependency) (rate(dependency_request_duration_seconds_bucket[5m]))', True),
    ("app: dependency errors", 'sum by (service, dependency) (rate(dependency_errors_total[5m]))', False),
    ("app: chaos faults",      'chaos_fault_active', True),
    ("app: cache ops",         'cache_operations_total', False),

    ("jobs: last success",     'job_last_success_timestamp_seconds', True),
    ("jobs: runs",             'sum by (job, result) (increase(job_runs_total[1h]))', True),
    ("jobs: duration",         'histogram_quantile(0.95, sum by (le, job) (rate(job_duration_seconds_bucket[30m])))', True),
    ("jobs: queue depth",      'queue_depth', True),
    ("sla: breaches",          'sum by (rule) (increase(sla_breaches_total[24h]))', False),

    ("watchdog: probe success", 'watchdog_probe_success', True),
    ("watchdog: failures",      'watchdog_probe_consecutive_failures', True),
    ("watchdog: restarts",      'watchdog_restarts_total', False),

    ("node: cpu",              '1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))', True),
    ("node: memory",           '1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)', True),
    ("node: load",             'node_load1', True),
    ("node: filesystem",       'node_filesystem_avail_bytes{fstype!~"tmpfs|overlay|squashfs|ramfs"}', True),
    ("node: network",          'sum(rate(node_network_receive_bytes_total[5m]))', True),

    # Container metrics come from the watchdog's Docker-API collector, not
    # cAdvisor: on Docker Desktop's containerd snapshotter cAdvisor cannot read
    # Docker's labels, so its series have no service name. See dockerstats.py.
    ("container: cpu",         'sum by (service) (docker_container_cpu_cores)', True),
    ("container: memory",      'sum by (service) (docker_container_memory_bytes)', True),
    ("container: mem limit",   'docker_container_memory_limit_bytes > 0', True),
    ("container: running",     'docker_container_running', True),
    ("container: restarts",    'docker_container_restart_count', True),
    ("container: health",      'docker_container_health', True),
    # prometheus_client appends _total to Counter names -- the Python symbol
    # is NET_RX = Counter("docker_container_network_receive_bytes", ...) but the
    # exposed series is docker_container_network_receive_bytes_total.
    ("container: network",     'rate(docker_container_network_receive_bytes_total[5m])', True),

    ("pg: up",                 'pg_up', True),
    ("pg: connections",        'pg_stat_database_numbackends{datname="obslab"}', True),
    ("pg: max_connections",    'pg_settings_max_connections', True),
    ("pg: commits",            'rate(pg_stat_database_xact_commit{datname="obslab"}[5m])', True),
    ("pg: buffer hit",         'rate(pg_stat_database_blks_hit{datname="obslab"}[5m])', True),
    ("pg: locks by mode",      'pg_locks_count{datname="obslab"}', True),
    ("pg: blocked sessions",   'pg_blocking_blocked_sessions', True),
    ("pg: longest block",      'pg_blocking_longest_block_seconds', True),
    ("pg: session states",     'pg_activity_states_active', True),
    ("pg: longest query",      'pg_activity_states_longest_active_seconds', True),
    ("pg: top statements",     'pg_statements_top_mean_time_ms', True),

    ("redis: memory",          'redis_memory_used_bytes', True),
    ("redis: commands",        'rate(redis_commands_processed_total[5m])', True),
    ("redis: hits",            'rate(redis_keyspace_hits_total[5m])', True),
    ("redis: clients",         'redis_connected_clients', True),

    ("nginx: requests",        'rate(nginx_http_requests_total[5m])', True),
    ("nginx: connections",     'nginx_connections_active', True),
    ("nginx: dropped",         'rate(nginx_connections_accepted[5m]) - rate(nginx_connections_handled[5m])', True),

    ("blackbox: health",       'probe_success{job="blackbox-http"}', True),
    ("blackbox: ready",        'probe_success{job="blackbox-ready"}', True),
    ("blackbox: duration",     'probe_duration_seconds{job="blackbox-http"}', True),
    ("blackbox: tls expiry",   'probe_ssl_earliest_cert_expiry - time()', True),
]


def query(base: str, expr: str, timeout: float = 15.0) -> dict:
    url = base.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://localhost:9090/prometheus",
                    help="Prometheus base URL including any route prefix")
    ap.add_argument("--quiet", action="store_true", help="only print problems")
    args = ap.parse_args()

    failed, empty_optional = [], []
    print(f"checking {len(CHECKS)} queries against {args.url}\n")

    for label, expr, required in CHECKS:
        try:
            body = query(args.url, expr)
        except Exception as exc:
            failed.append((label, f"request failed: {exc}"))
            print(f"  FAIL  {label:<26} {exc}")
            continue

        if body.get("status") != "success":
            err = body.get("error", "unknown error")
            failed.append((label, err))
            print(f"  FAIL  {label:<26} {err}")
            continue

        n = len(body["data"]["result"])
        if n == 0:
            if required:
                failed.append((label, "query is valid but returned no samples"))
                print(f"  EMPTY {label:<26} valid query, zero series -- metric missing or mislabelled")
            else:
                empty_optional.append(label)
                if not args.quiet:
                    print(f"  ..    {label:<26} no samples (expected on a healthy idle lab)")
        elif not args.quiet:
            print(f"  ok    {label:<26} {n} series")

    print()
    print(f"{len(CHECKS) - len(failed) - len(empty_optional)} ok, "
          f"{len(empty_optional)} empty-by-design, {len(failed)} broken")
    if failed:
        print("\nbroken queries -- a dashboard panel is silently blank for each of these:")
        for label, why in failed:
            print(f"  - {label}: {why}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
