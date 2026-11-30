# PromQL Revision (Hinglish)

Sirf PromQL. Baaki rounds ke liye [interview-questions.md](interview-questions.md).

---

## 1. Data model

```
http_requests_total{service="orders", method="GET", status="200"}  →  1472
└─────── metric name ──────┘└──────────── labels ────────────────┘    value
```

- **Sample** = (timestamp, float64). String value nahi hoti.
- **Series** = metric name + labels ka unique combination. Ek label value badli → **nayi series**.
- **Cardinality** = kitni series. `user_id` ya raw URL label banaya → lakhon series → Prometheus OOM.

| Type | Kya hai | Query kaise |
|---|---|---|
| **Counter** | Sirf badhta hai, restart pe 0 | `rate()`, `increase()` — **seedha kabhi nahi** |
| **Gauge** | Upar-neeche (memory, queue depth) | Seedha padho, `avg_over_time()` |
| **Histogram** | Buckets me counts (latency, size) | `histogram_quantile()` |
| **Summary** | App khud quantile deta hai | Seedha padho, **aggregate nahi ho sakta** |

> Histogram vs Summary: Histogram ke buckets server-side aggregate ho sakte hain, Summary ke quantiles nahi — isliye multi-instance me Histogram.

---

## 2. Selectors

```promql
http_requests_total                     # instant vector
http_requests_total{service="orders"}   # label filter
http_requests_total[5m]                 # range vector
http_requests_total offset 1h           # 1 ghanta pehle
```

| Matcher | Matlab |
|---|---|
| `=` | equal |
| `!=` | not equal |
| `=~` | regex (**fully anchored**) |
| `!~` | regex not |

```promql
status=~"5.."      # SAHI
status=~"5"        # GALAT - anchored hai, ^5$ match karega, 500 nahi
```

- `__name__` bhi ek label hai: `{__name__="up"}` = `up`. Slow hai, bacho.
- `{job=""}` = "ye label hai hi nahi".

---

## 3. rate / irate / increase

```promql
rate(http_requests_total[5m])        # per-second average
increase(http_requests_total[5m])    # total increase = rate * 300
irate(http_requests_total[5m])       # last 2 samples - spiky
```

| Function | Kab |
|---|---|
| `rate()` | **99% cases** — dashboards, alerts |
| `increase()` | "last 1 hour me kitne errors?" |
| `irate()` | Sirf fast spike dekhna ho |

**Teen rules:**

1. **Counter reset** `rate()` khud handle karta hai — drop ko reset maan leta hai, negative nahi deta.
2. **Window >= 4 x scrape_interval.** 15s scrape → `[5m]` default rakho. Chhota window = khaali graph.
3. **Extrapolation** hoti hai window ke edges pe — `increase()` 2.0001 de sakta hai jab actual 2 tha. Design hai, bug nahi.

**Golden rule:**

```promql
sum(rate(http_requests_total[5m])) by (service)    # SAHI
rate(sum(http_requests_total)[5m:])                # GALAT
```

> `sum()` ke baad series identity khatam, to `rate()` ko counter reset ka pata nahi chalta. Ek restart poora graph galat kar dega. **rate() andar, sum() bahar.**

---

## 4. Aggregation

```promql
sum(rate(x[5m]))                       # sab milake
sum by (service) (rate(x[5m]))         # per service
sum without (instance) (rate(x[5m]))   # instance hatao
```

| Operator | Kaam |
|---|---|
| `sum` | rates, counts |
| `avg` | ratios, percentages |
| `min` / `max` | kam / zyada |
| `count` | kitni **series** (values ka sum nahi) |
| `topk(5,…)` / `bottomk(5,…)` | top / bottom 5 |
| `quantile(0.95,…)` | series ke **across** (histogram p95 nahi) |
| `group` | sirf labels chahiye |

- `without` zyada safe hai: naya label (`region`) aaya to `by` wali query use ignore kar degi, `without` wali include kar legi.

```promql
count(up)                      # kitne targets
sum(up)                        # kitne UP
count(up == 0) or vector(0)    # kitne DOWN - "or vector(0)" zaroori
```

> `count(up == 0)` jab koi down nahi hota to **empty** deta hai, `0` nahi — Grafana "No data" dikhayega.

---

## 5. Histograms

```
..._bucket{le="0.1"}   # CUMULATIVE count <= 0.1s
..._sum                # total seconds
..._count              # total requests    (= le="+Inf")
```

**Ye query yaad karo:**

```promql
histogram_quantile(0.95,
  sum by (le) (rate(http_request_duration_seconds_bucket[5m]))
)
```

```promql
# GALAT - le label aggregate me nahi, NaN milega
histogram_quantile(0.95, sum(rate(..._bucket[5m])))

# GALAT - rate ke bina, process start se ka lifetime p95
histogram_quantile(0.95, ..._bucket)

# SAHI - per service
histogram_quantile(0.95, sum by (le, service) (rate(..._bucket[5m])))
```

**Average latency:**

```promql
rate(..._sum[5m]) / rate(..._count[5m])
```

> Average dashboard pe nahi rakhte: 1000 requests 10ms + 10 requests 10s = average 110ms, lagega sab theek hai, par 10 users ke liye site tooti hai. Tail matter karta hai.

**Do caveats:**

- `histogram_quantile()` **interpolation** hai. Jis bucket me quantile girta hai usme linear interpolate karta hai — 52 MB response pe p95 ne 97 MB dikhaya, kyunki top bucket `1e8` thi. Buckets wahan dense rakho jahan threshold hai.
- **Window query ke meaning ka hissa hai.** `[5m]` pe p95 96 KB dikha jab 52 MB responses the, kyunki healthy traffic majority tha. Incident ke time chhota window, trend ke liye bada.

---

## 6. Golden signals — ready queries

```promql
# 1. TRAFFIC
sum by (service) (rate(http_requests_total{route!~"/health|/ready|/metrics"}[5m]))

# 2. ERRORS - ratio, count nahi
sum by (service) (rate(http_requests_total{status=~"5..",route!~"/health"}[5m]))
  / sum by (service) (rate(http_requests_total{route!~"/health"}[5m]))

# 3. LATENCY
histogram_quantile(0.95, sum by (le, service) (rate(http_request_duration_seconds_bucket[5m])))

# 4. SATURATION
db_pool_connections_in_use / db_pool_connections_max
http_requests_inflight
1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)
```

**Do baatein jo interviewer notice karega:**

1. **Health/metrics routes exclude** — probe har 15s chalta hai, include kiya to wo hi zyadatar traffic ban jaata hai.
2. **Errors ratio me** — "50 errors" ka matlab nahi; 100 me se the ya 100,000 me se?

**Paanchva signal jo log nahi dekhte:**

```promql
histogram_quantile(0.95, sum by (le, service, route) (rate(http_response_size_bytes_bucket[5m])))
```

> Screen slow, CPU idle, DB idle, errors zero. API poora order history ek 40-50 MB JSON me bhej rahi thi. Latency aur error rate dono normal — **sirf response size ne pakda.**

---

## 7. Vector matching

Default **one-to-one**: dono side ke labels exactly match hone chahiye.

```promql
db_pool_connections_in_use / db_pool_connections_max      # labels same

sum by (service) (rate(errors_total[5m]))
  / on (service)
sum by (service) (rate(requests_total[5m]))               # sirf service pe match

metric_a / ignoring (instance) metric_b                   # instance ignore
```

**`group_left` — many-to-one.** Jab ek side pe zyada series hain:

```promql
sum by (service) (docker_container_memory_bytes)
  / on (service) group_left
sum by (service) (docker_container_memory_limit_bytes)

# info metric se label uthana - classic use case
sum by (service) (rate(http_requests_total[5m]))
  * on (service) group_left (version)
app_build_info
```

> `group_left` = left side pe many, right pe one. Jo extra labels chahiye wo brackets me: `group_left(version)`. Mainly `kube_pod_labels` / `app_build_info` jaise metadata metrics se join karne ke liye.

```promql
up == 0 or vector(0)      # fallback
metric_a and metric_b     # a ki values jahan b exist karta hai
metric_a unless metric_b  # a ki values jahan b exist NAHI karta
```

---

## 8. Absence pe alert

Sabse khatarnak outage wo hai jisme **kuch nahi hota** — scheduler band, koi error nahi, koi traffic nahi, koi log nahi.

```promql
absent(up{job="orders"})                         # series hi nahi hai
absent_over_time(up{job="orders"}[10m])          # 10 min se nahi dikha
up{job="orders"} == 0                            # target down

# SABSE USEFUL
time() - job_last_success_timestamp_seconds{job="sla_scan"} > 300

rate(job_runs_total{job="sla_scan"}[30m]) == 0   # counter aage nahi badh raha
changes(process_start_time_seconds[1h]) > 2      # restart loop
resets(http_requests_total[1h]) > 2
```

> `absent()` abhi dekhta hai — ek missed scrape pe false positive. `absent_over_time([10m])` production me use karo.

> **Interview answer:** "Main `job_last_success_timestamp_seconds` export karta hoon aur alert karta hoon `time() - last_success > 5 * expected_interval`. Error rate pe alert silent scheduler failure kabhi nahi pakdega, kyunki errors hi nahi aate. **Absence pe alert karna padta hai, presence pe nahi.**"

---

## 9. Prediction aur trend

```promql
predict_linear(node_filesystem_avail_bytes[6h], 4*3600) < 0   # 4h me full?
deriv(process_resident_memory_bytes[30m]) > 0                 # leak
delta(node_memory_MemAvailable_bytes[1h])                     # window ka farak
```

| Function | Metric type |
|---|---|
| `predict_linear(v[d], t)` | Gauge — `t` second aage |
| `deriv(v[d])` | Gauge — per-second derivative |
| `delta(v[d])` | Gauge — first/last ka farak |
| `increase(v[d])` | **Counter** — reset handle karta hai |

> Disk pe static 85% threshold do tarah se galat: 1 saal se 86% pe khadi disk = noise; 60% pe tezi se girti disk = asli problem par alert nahi. `predict_linear` rate-of-change dekhta hai.

---

## 10. Subqueries

```promql
max_over_time(  rate(http_requests_total[5m])[1h:1m]  )
#               └── inner query ──────────┘ └ range:step ┘
```

Syntax: `<instant-query>[<range>:<step>]`

```promql
# last 24h me p95 ka peak
max_over_time(
  histogram_quantile(0.95, sum by (le) (rate(..._bucket[5m])))[24h:5m]
)
```

> Mehnge hain — inner query har step pe chalti hai. Dashboard pe baar-baar chalne wali subquery ko recording rule bana do.

---

## 11. Recording aur Alert rules

```yaml
groups:
  - name: service_slos
    interval: 30s
    rules:
      - record: service:error_ratio5m
        expr: |
          sum by (service) (rate(http_requests_total{status=~"5.."}[5m]))
            / sum by (service) (rate(http_requests_total[5m]))

      - alert: HighErrorRate
        expr: service:error_ratio5m > 0.05
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "{{ $labels.service }} error rate {{ $value | humanizePercentage }}"
          runbook_url: "https://runbooks/high-error-rate"
```

- **Naming:** `level:metric:operation` → `service:error_ratio5m`. Colon sirf recording rules me, raw metrics me kabhi nahi.
- **`for: 5m`** = condition 5 min continuously sach rahe tab firing. Beech me state `pending`. Flapping rokta hai.
- `promtool check rules` aur `promtool test rules` — alert rules ka **unit test**, CI me.

**Multi-window burn rate (senior answer):**

```promql
(sum(rate(errors[1h])) / sum(rate(total[1h])) > 0.05)
and
(sum(rate(errors[5m])) / sum(rate(total[5m])) > 0.05)
```

> Bada window confirm karta hai problem asli thi, chhota window confirm karta hai **abhi bhi** chal raha hai. Isse recovered incident ka alert firing nahi rehta.

---

## 12. Functions quick reference

```promql
clamp_min(x, 0)   clamp_max(x, 100)   round(x, 0.01)   ceil(x)  floor(x)  abs(x)
sort(x)           sort_desc(x)
vector(0)         # scalar -> instant vector (fallback)
scalar(x)         # single-series vector -> scalar
time()            # query evaluation ka unix time
timestamp(x)      # sample ka timestamp

# range vector lete hain
avg_over_time(x[1h])    max_over_time(x[1h])    min_over_time(x[1h])
sum_over_time(x[1h])    count_over_time(x[1h])  stddev_over_time(x[1h])
last_over_time(x[1h])   present_over_time(x[1h])
quantile_over_time(0.95, x[1h])

label_replace(up, "host", "$1", "instance", "([^:]+):.*")
label_join(up, "target", "/", "job", "instance")
```

**`clamp_min` ka asli use** — zero se divide:

```promql
sum(rate(hits[5m])) / clamp_min(sum(rate(hits[5m])) + sum(rate(misses[5m])), 0.001)
```

> Zero se divide pe `NaN` aata hai, Grafana use drop kar deta hai — panel khaali dikhta hai aur lagta hai monitoring hi nahi hai.

**Availability:**

```promql
avg(avg_over_time(probe_success[24h]))
```

> Uptime number aisa hona chahiye ki **window aur probe define kar sako**. "99.9%" bolne se pehle: kaunsa probe, kis window pe, aur "up" ka definition kya.

---

## 13. Top 12 traps

| # | Trap | Sahi |
|---|---|---|
| 1 | `rate(sum(...))` | `sum(rate(...))` |
| 2 | Counter seedha plot | `rate()` / `increase()` |
| 3 | Gauge pe `rate()` | `deriv()` / `delta()` |
| 4 | `histogram_quantile` me `le` drop | `sum by (le, ...)` |
| 5 | `histogram_quantile` bina `rate()` | lifetime p95 milega |
| 6 | Window < 4x scrape interval | `[5m]` default |
| 7 | Error **count** pe alert | error **ratio** pe |
| 8 | Health/metrics routes include | `route!~"/health\|/ready\|/metrics"` |
| 9 | `count(up == 0)` empty deta hai | `or vector(0)` |
| 10 | Zero se divide, khaali panel | `clamp_min(denom, 0.001)` |
| 11 | High-cardinality label (user_id, URL) | route **template**: `/orders/{id}` |
| 12 | Scrape config me `service` label | Prometheus `exported_service` kar dega |

**Trap 12 detail** — app har metric pe `service="orders"` bhejta hai. Scrape config me bhi `service` set kiya to Prometheus target ki value rakhta hai aur app wali ko **`exported_service`** rename kar deta hai. Saari queries chup-chap kuch match nahi karti, **koi error nahi**.

> Rule: target `instance` ka owner, application `service` ka owner. (`honor_labels: true` behaviour badalta hai — pushgateway/federation me wahi chahiye.)

**Trap 11 detail** — cardinality = labels ke unique combinations ka product.
10 services x 5 methods x 20 routes x 8 statuses = 8,000 series (theek hai).
Usme `user_id` (10,000 users) = 80,000,000 series (Prometheus mar gaya).

```promql
# cardinality kaun kha raha hai
prometheus_tsdb_head_series
topk(10, count by (__name__)({__name__=~".+"}))
topk(10, count by (job)({__name__=~".+"}))
```

---

## 14. Blank panel debug — order me bolo

1. **Query sahi hai?** Grafana **Explore** me chalao. Wahan bhi khaali = panel ka issue nahi.
2. **Metric exist karta hai?** Metric name alone, bina labels. Nahi mila = scrape issue. Mila = **labels galat**.
3. **Target up hai?** Prometheus → Status → Targets. `lastError` kya hai?
4. **Labels match?** `{__name__="http_requests_total"}` chalao, actual labels dekho. Yahan `exported_service` pakda jaata hai.
5. **Time range?** Panel 1h dikha raha hai, data 3h purana.
6. **Rate window chhota?** `[30s]` with 15s scrape = 2 samples.
7. **Division by zero?** `NaN` Grafana drop karta hai. `clamp_min`.
8. **Datasource sahi hai?**
9. **Zero vs empty?** `count(x == 0)` empty deta hai jab kuch zero nahi.
10. **Recording rule load hua?** Query `service:error_ratio5m` use kar rahi hai par rule nahi hai.

---

## 15. Interview se 10 minute pehle — sirf ye

1. `sum(rate(x[5m]))` — **rate andar, sum bahar.**
2. `histogram_quantile(0.95, sum by (le) (rate(x_bucket[5m])))` — **`le` chahiye.**
3. Errors **ratio** me. Health routes **exclude**.
4. Absence pe alert: `time() - job_last_success > 5 * interval`.
5. Disk/memory pe `predict_linear`, static threshold nahi.
6. Cardinality: route template, kabhi `user_id` nahi.
7. Scrape config me `service` label mat daalo — `exported_service` ban jayega.
8. Khaali panel: Explore → metric name alone → Targets.
9. `window >= 4 x scrape_interval`.
10. `count(... == 0)` pe `or vector(0)`.

**Aur mera incident wala jawab:**

> "Slow screen tha, CPU idle, DB idle, errors zero. Response-size metric ne pakda ki API 40-50 MB ka JSON bhej rahi thi — pagination nahi thi. Fix pagination tha, aur maine response size pe alert add kiya. Doosra incident: orders API burst me lock timeout de rahi thi bina kisi deploy ke — cause ek doosra backend tha jo wahi database share karta tha aur reporting job me row locks hold karta tha. **Sabak: jo service break ho rahi hai aur badli nahi hai, uske datastore pe aur kaun baitha hai ye poochna chahiye.**"
