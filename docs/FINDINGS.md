# Real bugs found while building this lab

Not hypotheticals. Each of these actually broke, was diagnosed, and was fixed
here. They are worth more in an interview than any amount of tool knowledge,
because they are all about the gap between "the dashboard is green" and "the
system works".

---

## 1. A slow endpoint caused a restart, and the restart hid the cause

**The best finding in the lab.** It emerged on its own while testing the
oversized-payload scenario.

**What happened.** With `big_payload` injected, `GET /orders` built a 52 MB JSON
document and took 24 seconds. During that window the watchdog's `/health` probe
timed out three times in a row, so the watchdog restarted the container.

```
"msg":"health probe failed","target":"orders","detail":"ReadTimeout",
"consecutive_failures":3,"threshold":3,"probe_ms":3005.6
"msg":"container restarted","target":"orders",
"reason":"3 consecutive failed /health probes (ReadTimeout)"
```

**Why.** `/health` is cheap and has no dependencies -- it is a correct liveness
endpoint. But the service runs a single uvicorn worker, and serialising 52 MB of
JSON blocks the event loop. A cheap endpoint is still unreachable if nothing can
get to it.

**Why it matters.** The monitoring made the outage worse. A slow screen became
an availability incident, and the restart dropped the in-flight requests, which
destroyed the evidence. Reading only the dashboard, you see a service that
restarts under load -- and you go hunting for a memory leak.

**The three fixes, in order of honesty:**

1. Paginate the endpoint. The 52 MB document should never exist. *(The actual
   fix.)*
2. Run more than one worker, so a blocked worker does not take the health
   endpoint down with it. Set `UVICORN_WORKERS=2` and the same fault stops
   causing restarts. A mitigation, not a fix -- the screen is still slow.
3. Tune the probe: longer timeout, higher failure threshold. The least honest
   option. It makes the symptom quieter and changes nothing.

**Reproduce it:**

```bash
curl -s -X POST http://localhost:8099/scenarios/oversized-payload/start
python scripts/python/loadgen.py --rps 2 --duration 120
docker logs obs-watchdog | grep orders
docker inspect obs-orders --format '{{.RestartCount}}'
curl -s -X DELETE http://localhost:8099/faults
```

---

## 2. A service that was permanently not-ready, with no error anywhere

**What happened.** On a cold `compose up`, `search` came up and stayed
`ready=false` forever. `/api/status` showed it. Nothing else did.

**Why.** The index was built in a one-shot FastAPI startup hook. On first boot
Postgres was still running its init scripts, so the build failed once -- and
nothing ever retried. Readiness reported it honestly; no code was listening.

**Fix.** A background keeper that retries with exponential backoff until the
first build succeeds, then refreshes on a long interval
(`services/search/main.py`).

**The lesson.** Startup must tolerate a dependency that is not up yet. In
Kubernetes this is the difference between a pod that becomes ready late and a
pod that never becomes ready at all.

---

## 3. Nginx returned 404 from a backend that was perfectly healthy

**What happened.** `GET /chaos/targets` through nginx returned a FastAPI 404 and
`/mail/` returned 500, while both backends answered fine when called directly.

**Why.** Two separate nginx behaviours, both triggered by using a *variable* in
`proxy_pass` -- which is required if you want names resolved at request time
rather than at startup:

1. With a variable, nginx stops doing location-prefix replacement. The original
   URI is forwarded untouched, so `/chaos/targets` arrived at the backend as
   `/chaos/targets` -- a route that does not exist.
2. `rewrite ^/chaos/(.*)$ /$1 break;` did not help, it made it worse. `rewrite`
   and `set` are both rewrite-module directives, and `break` ends that phase, so
   the `set $chaos ...` on the next line never ran and `proxy_pass` got an empty
   variable:

   ```
   [warn] using uninitialized "chaos" variable
   [error] invalid URL prefix in "http://"
   ```

**Fix.** Capture the tail in the location regex, which has no ordering problem:
`location ~ ^/chaos/(?<chaospath>.*)$` then
`proxy_pass http://$chaos/$chaospath$is_args$args;`.

---

## 4. An "unhealthy" container that was serving traffic perfectly

**What happened.** `docker compose ps` showed nginx unhealthy. It was answering
every request.

**Why.** The healthcheck ran `wget -qO- http://localhost/health`. Busybox wget
resolves `localhost` to `::1` first, and nginx was listening only on IPv4 -- so
the check got `connection refused` from a healthy server.

**Fix.** Probe `127.0.0.1`, not `localhost`.

**The lesson.** The same failure shows up in Kubernetes liveness probes, load
balancer health checks and monitoring agents. "Connection refused" on a service
you can reach from somewhere else is almost always an address-family or
bind-address problem, not a dead process.

---

## 5. cAdvisor: a monitoring target that scraped green and delivered nothing

**What happened.** cAdvisor's Prometheus target was `up`. Every per-container
panel was empty.

**Why.** Docker Desktop stores images with the containerd snapshotter
("overlayfs" driver). cAdvisor's Docker handler cannot resolve a container's
read-write layer in that layout, logs
`failed to identify the read-write layer ID` for every container, and drops them
all -- while still serving host-level cgroup metrics, so the scrape succeeds.
Pointing it at containerd instead
(`--containerd=/run/containerd/containerd.sock --containerd-namespace=moby`)
does produce container metrics, but with an empty `name` and none of Docker's
labels, because containerd does not store them.

**Fix.** The watchdog reads the Docker Engine API directly and exports
`docker_container_*` with a proper `service` label
(`services/watchdog/dockerstats.py`). cAdvisor was removed rather than left
running; the working configuration stays commented in `docker-compose.yml`,
because on a normal Linux host cAdvisor is the right tool.

**The lesson, and the reason `promql_check.py` exists.** A green scrape target is
not coverage. An empty panel looks exactly like a quiet system -- the worst
failure mode in monitoring, because you believe you are watching something you
are not. So the queries behind the dashboards are asserted by a test, not
trusted.

---

## 6. Two different things exporting the same metric name

**What happened.** The watchdog exported `probe_success{service,target}`. So does
`blackbox_exporter`, as `probe_success{instance,job}`.

**Why it is a problem.** Prometheus accepts it -- one metric family, two label
sets. Any query that aggregates without being specific then silently averages
two unrelated measurements together.

**Fix.** Renamed to `watchdog_probe_success`. Prefix a metric with the thing that
produces it.

---

## 7. A metric label Prometheus silently renames

Not a bug that happened -- a trap that was avoided, and a good interview answer.

`obslib` already sets `service="orders"` on every application metric. If the
scrape config *also* set a `service` label, Prometheus would keep the target's
value and rename the application's to `exported_service`. Every dashboard query
would then match nothing, with no error anywhere.

The rule written into `infra/prometheus/prometheus.yml`: the target owns
`instance`, the application owns `service`.

---

## 8. p95 from a histogram is an interpolation, not a measurement

During the payload incident the response-size p95 read **97 MB** for a response
that was actually **52 MB**.

Nothing was broken. The top finite bucket boundary is `1e8`, the samples landed
between `5e7` and `1e8`, and `histogram_quantile` interpolates linearly within
whichever bucket the quantile falls in. The answer is only as precise as the
bucket edges.

Two consequences worth saying out loud:

- Choose buckets around the thresholds you care about. The latency buckets here
  are dense near 0.5s because that is the SLO.
- Anything beyond the last finite bucket is unmeasurable: `+Inf` has no upper
  edge, so the quantile saturates and stops telling the truth.

From the same incident: with a `[5m]` rate window the p95 read 96 KB, because
five minutes of healthy traffic outweighed two minutes of 52 MB responses. The
window is part of the query's meaning -- a short window during an incident, a
long one for a trend.

---

## 9. Log noise that would have cost real money

**What happened.** After the watchdog started polling 20 containers every 15
seconds, it emitted roughly 80 log lines a minute -- all of them
`httpx` logging `HTTP Request: GET ... 200 OK` at INFO.

**Why it matters.** It buries the lines that mean something, and in a hosted log
backend it is billed volume for zero information.

**Fix.** `obslib/logstruct.py` sets `httpx`, `httpcore`, `urllib3` and `asyncio`
to WARNING. Their warnings and errors still come through.

**The lesson.** Library loggers default to useful-once, noise-forever. Setting
third-party log levels is part of configuring logging, not an optimisation.

---

## 10. A blocking Redis call in an async middleware, on every request

**The most expensive bug in the lab, and entirely self-inflicted.**

**What happened.** Under a modest 12 req/s the whole stack fell over: the load
generator could only achieve ~1-2 req/s, average latency was 3-10 seconds,
and requests failed with `TimeoutError` and 503s. No fault was injected.
Postgres was idle: longest query 5.8 ms, connection pools at 0%. Host CPU 70%
across 4 cores, with no single container above 0.40 cores.

So nothing was busy and nothing was waiting on the database. The time was
going somewhere else.

**Why.** `chaos.get_all()` is called on every request from inside the
`async` observability middleware, and the first version of it did this:

```python
def _client() -> redis.Redis:
    return redis.Redis.from_url(REDIS_URL, ...)   # a NEW client per call

def get_all() -> dict:
    raw = _client().get(_KEY)                     # blocking I/O
```

Two faults in four lines:

1. **A new TCP connection per request.** `from_url` builds a fresh client and
   pool every time, so nothing was ever reused.
2. **Blocking I/O inside the event loop.** An `async def` middleware that
   calls a synchronous Redis client stops the loop for the whole round trip.
   The service could not overlap anything: every request serialised behind a
   Redis call.

`/health` and `/ready` paid the same cost, which is why the watchdog's probes
started timing out and healthy services were restarted.

**Fix.** Two changes, both necessary:

1. One module-level pooled client for the process, instead of one per call.
2. A background thread refreshes the fault state into memory once a second,
   and the request path reads that dict. Zero I/O on the hot path. Writes are
   write-through, so `POST /chaos/{fault}` and the very next request agree.

A fault now takes up to a second to take effect. That is irrelevant for a
fault you injected by hand, and it is the whole cost of the fix.

**Measured, same load generator, same 12 req/s heavy profile:**

| | Before | After |
|---|---|---|
| Requests completed in ~100s | ~140 | 745 |
| Average latency | 3.1-10.5 s | 137 ms |
| Failures | `TimeoutError`, 503s | zero |

Roughly a 23x improvement in latency, and the service finally reaches the
offered load.

**The lesson, and why it is a good interview answer.** All four golden signals
pointed away from the cause. Traffic was low, errors were a symptom, latency
said "slow" without saying where, and saturation metrics were clean *because
the resource being exhausted was the event loop, and nothing was measuring
it*. The clue was the shape: slow, with nothing busy. That means waiting -
and the only thing left to wait on, once the database was ruled out, was the
application's own concurrency.

Two habits come out of it:

- Never call a synchronous client from an `async` function. If a library has
  no async version, push the call to a thread pool - or, better, get it off
  the request path entirely.
- Anything on the hot path should be measured. A per-request Redis call that
  nothing graphed was invisible until load made it obvious.
