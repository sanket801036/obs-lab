# obs-lab

A production-shaped monitoring, alerting and incident-response lab you can run
on one laptop. Twelve Python services on Linux containers behind Nginx with
HTTPS, a full observability stack, email alerting, automation scripts in Bash,
PowerShell and Python, and a set of deliberately broken scenarios to practise
root-cause analysis against.

It exists to make interview answers concrete. Every claim you would make about
monitoring, alerting, watchdogs, SLA engines or RCA has something running here
that you can open, break and explain.

## What is inside

| Layer | Pieces |
|---|---|
| Application | `api-gateway`, `auth`, `users`, `orders`, `inventory`, `payments`, `notifications`, `reports`, `search`, `scheduler` |
| Operations | `watchdog` (health probes + auto-restart), `chaos-controller` (fault injection) |
| Data | Postgres 16 (shared, `pg_stat_statements` on), Redis 7 |
| Edge | Nginx 1.27, TLS, JSON access logs |
| Mail | MailHog -- real SMTP, nothing leaves the machine |

| Observability | Prometheus, Grafana (6 dashboards as code), node / postgres / redis / nginx / blackbox exporters |

Phase 3 onward adds Loki, Tempo, Alertmanager, the automation scripts, the
scenario drills and the Kubernetes deployment. See
[docs/PHASES.md](docs/PHASES.md).

**Read [docs/FINDINGS.md](docs/FINDINGS.md)** -- nine real bugs that happened
while building this, with cause and fix. That file is the most useful thing here.

## Running it

```bash
./scripts/bash/make-certs.sh     # once: self-signed TLS for nginx
                                 # on Windows: .\scripts\powershell\Make-Certs.ps1
docker compose up -d --build     # first run builds 12 images
docker compose ps                # everything should be healthy
docker compose logs -f orders    # JSON logs, one object per line
docker compose down              # stop;  add -v to wipe the database too
```

Certificates and private keys are not in the repository, so the cert script is
the one required step before the first `up`. A key committed to git is a key
you have to treat as compromised.

## URLs

| What | URL |
|---|---|
| Gateway, direct | http://localhost:8001 |
| Gateway, via Nginx + TLS | https://localhost:8443 (self-signed, use `curl -k`) |
| Health roll-up of all services | http://localhost:8001/api/status |
| The dashboard screen | http://localhost:8001/api/dashboard |
| Chaos controller | http://localhost:8099 |
| Watchdog | http://localhost:8098/watchdog |
| Grafana (admin / admin, or browse anonymously) | http://localhost:3000/grafana/ |
| Prometheus | http://localhost:9090/prometheus/ |
| MailHog (every alert email lands here) | http://localhost:8025 |
| Postgres | `localhost:55432`, user `obs`, password `obs`, db `obslab` |
| Redis | `localhost:56379` |

Nginx also fronts `/grafana/`, `/prometheus/`, `/alertmanager/`, `/mail/` and
`/chaos/` on port 8443.

## Every service exposes the same four endpoints

This uniformity is the point. Prometheus, Nginx, the watchdog and Kubernetes
all depend on it.

| Endpoint | Meaning |
|---|---|
| `GET /health` | Liveness. No dependencies. "The process is responsive." A failure here means *restart me*. |
| `GET /ready` | Readiness. Checks Postgres/Redis/etc. A failure means *take me out of the load balancer* -- not *kill me*. |
| `GET /metrics` | Prometheus scrape target. |
| `GET /chaos` | Which faults are currently injected. |

The liveness/readiness distinction is load-bearing here: the watchdog restarts
on `/health` failures and deliberately ignores `/ready` failures, because
restarting a service that is merely waiting on its database just hides the
real problem.

## The two incidents this lab reproduces

**1. Oversized API response.** The orders list screen was slow and nothing in
the usual places explained it -- CPU idle, database fine, no errors. The API
was returning every order with every line item in a single document.

```bash
# the fix: bounded response
curl -s -o /dev/null -w '%{size_download} bytes in %{time_total}s\n' \
  'http://localhost:8001/api/orders?page=1&limit=20'
# -> ~26000 bytes in ~0.18s

# the bug, still reproducible on demand
docker exec obs-orders curl -s -o /dev/null \
  -w '%{size_download} bytes in %{time_total}s\n' \
  http://localhost:8000/orders/legacy/all
# -> ~52000000 bytes in ~7.6s
```

The metric that finds this is response *size*, which almost nobody graphs:

```promql
histogram_quantile(0.95,
  sum(rate(http_response_size_bytes_bucket{service="orders"}[5m])) by (le))
```

**2. A second backend on a shared database.** The orders write path started
failing with lock timeouts in bursts. Orders had not been deployed. A separate
reporting backend shared the database and held row locks on `orders` while it
aggregated.

```bash
# start the reporting job that takes the locks
curl -s -X POST 'http://localhost:8099/scenarios/shared-db-scheduler/start'

# the orders write path now fails -- with nothing wrong in orders
curl -s -X POST 'http://localhost:8001/../' -o /dev/null   # see runbooks/
docker exec obs-orders curl -s -X POST \
  'http://localhost:8000/orders/1/status?status=shipped'

# who is actually holding the lock
docker exec obs-reports curl -s http://localhost:8000/reports/db/locks

# clean up
curl -s -X DELETE http://localhost:8099/faults
```

The lesson worth saying out loud: when a service breaks and it did not change,
ask who *else* talks to its datastore.

## Breaking things on purpose

```bash
curl -s http://localhost:8099/scenarios          # 12 named incidents
curl -s -X POST http://localhost:8099/scenarios/dependency-latency/start
curl -s http://localhost:8099/state              # what is broken right now
curl -s -X DELETE http://localhost:8099/faults   # reset everything
```

Or inject a single fault:

```bash
curl -s -X POST 'http://localhost:8099/inject/payments/error_rate?value=0.3'
curl -s -X POST 'http://localhost:8099/inject/search/cpu_burn?value=4'
curl -s -X POST 'http://localhost:8099/inject/orders/pool_hog?value=5'
```

Faults live in Redis, not in process memory, so a restart does **not** clear
them. That is deliberate: a fault that heals on restart teaches
restart-and-pray instead of root cause.

Available faults: `latency_ms`, `error_rate`, `cpu_burn`, `mem_leak_mb`,
`db_slow_ms`, `pool_hog`, `unhealthy`, `not_ready`, `big_payload`,
`disk_fill_mb`, `crash`.

## Giving the dashboards something to show

Every `rate()` is zero on an idle lab, so "healthy" and "not running" look
identical. Run the load generator in its own terminal and leave it there:

```bash
python scripts/python/loadgen.py --rps 12 --profile heavy
```

Then check that every dashboard query actually returns data -- a green scrape
target is not coverage:

```bash
python scripts/python/promql_check.py
```

Dashboards are generated, not hand-written. Edit
`scripts/python/build_dashboards.py` and run it; Grafana reloads from disk
within 20 seconds.

## Layout

```
services/_shared/obslib/   metrics, structured logging, db pool, chaos -- shared by all 12
services/<name>/main.py    one service, one file
infra/nginx/               TLS edge, JSON access log format
infra/postgres/            schema + seed (40k orders, 120k line items, SLA rules)
scripts/bash|powershell|python|systemd
scripts/python/build_dashboards.py   the 6 dashboards, as code
scripts/python/promql_check.py       asserts every panel's query returns data
scripts/python/loadgen.py            traffic generator
infra/prometheus/                    scrape config, relabelling, blackbox jobs
infra/grafana/                       datasources + dashboard provisioning
docs/FINDINGS.md                     real bugs found building this -- read this one
docs/PHASES.md                       what each phase adds
scenarios/ runbooks/ rca/ prep/ k8s/
```
