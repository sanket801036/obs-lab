# PromQL Cheat Sheet — Interview ke liye (Hinglish)

Comviva L2 Tool & Automation Engineer (Grafana / Observability) round ke liye.
Har section me pehle **concept**, phir **query**, phir **interview me kya bolna hai**.

Jo queries yahan hain, wo saari `obs-lab` project pe chal chuki hain — matlab
tum "ye query maine likhi hai" bol sakte ho, aur panel bhi dikha sakte ho.

---

## 0. Pehle 60 second: Prometheus ka data model

Ye base hai. Ye clear nahi hoga to aage sab guess lagega.

```
http_requests_total{service="orders", method="GET", status="200"}  →  1472
└─────── metric name ──────┘└──────────── labels ────────────────┘    value
```

- **Sample** = (timestamp, float64). Bas. Koi string value nahi hoti.
- **Time series** = metric name + labels ka ek unique combination. Ek bhi label
  value badal gayi → **nayi series**.
- **Cardinality** = kitni unique series. Yahi Prometheus ko maarta hai.
  `user_id` ya raw URL ko label banaya → lakhon series → OOM.

### Char metric types

| Type | Kya hai | Kaise query karte hain |
|---|---|---|
| **Counter** | Sirf badhta hai, restart pe 0 | `rate()`, `increase()` — **kabhi seedha nahi** |
| **Gauge** | Upar-neeche jaata hai (memory, temperature, queue depth) | Seedha padho, `avg_over_time()`, `max_over_time()` |
| **Histogram** | Bucket me counts — latency, size | `histogram_quantile()` |
| **Summary** | App khud quantile calculate karta hai | Seedha padho, **aggregate nahi kar sakte** |

> **Interview answer:** "Counter sirf badhta hai, isliye uski absolute value
> bekaar hai — process ke start se ka total hai. Meaning `rate()` se aati hai.
> Gauge current state hai, seedha padh sakte ho. Histogram aur Summary me farak
> ye hai ki Histogram ke buckets server-side aggregate ho sakte hain, Summary ke
> quantiles nahi — isliye multi-instance setup me Histogram use karte hain."

---

## 1. Selectors — data uthana

```promql
http_requests_total                          # instant vector: har series ki 1 latest value
http_requests_total{service="orders"}        # label se filter
http_requests_total[5m]                      # range vector: 5 min ka data
http_requests_total offset 1h                # 1 ghanta pehle ka
http_requests_total @ 1700000000             # exact timestamp pe (@ modifier)
```

### Char matchers — yaad rakho

| Matcher | Matlab | Example |
|---|---|---|
| `=` | exactly equal | `status="200"` |
| `!=` | not equal | `status!="200"` |
| `=~` | regex match (fully anchored) | `status=~"5.."` |
| `!~` | regex NOT match | `route!~"/health\|/metrics"` |

**Do important baatein:**

1. Regex **fully anchored** hota hai — `status=~"5.."` apne aap `^5..$` ban jaata
   hai. `5` likhne se `500` match nahi hoga, `5.*` likhna padega.
2. `{__name__=~"http_.*"}` — metric name bhi ek label hai (`__name__`). Lekin
   isse bacho, bahut slow hai.

```promql
# empty label value = "ye label hai hi nahi" ke barabar
up{job="node"}            # job label ki value node
up{job=""}                # job label absent hai
{__name__="up"}           # up ke barabar
```

> **Interview trap:** "`http_requests_total{status=~"5"}` kyun kaam nahi karega?"
> Jawab: regex anchored hai, `^5$` match karega, aur status `500` hai. `5..`
> ya `5.*` chahiye.

---

## 2. rate() / irate() / increase() — **sabse zyada poocha jaata hai**

Counter ki value bekaar hai. Change rate matter karta hai.

```promql
rate(http_requests_total[5m])        # per-second average, 5 min window
increase(http_requests_total[5m])    # total increase = rate * 300
irate(http_requests_total[5m])       # sirf last 2 samples se — spiky
```

### Teeno me farak — ek line me

| Function | Kya karta hai | Kab use karo |
|---|---|---|
| `rate()` | Pure window ka per-second average | **99% cases**. Dashboards, alerts |
| `increase()` | Window me total kitna badha | "Last 1 hour me kitne errors?" |
| `irate()` | Last 2 samples ka rate | Sirf fast-moving spike dekhna ho |

### Teen cheezein jo interview me bolni chahiye

**1. Counter reset handling.** Service restart hui → counter 0 ho gaya.
`rate()` isko automatically handle karta hai — wo drop ko reset maan leta hai,
negative rate nahi deta. Agar tum khud `delta()` se calculate karte to galat
negative value aati.

**2. Window rule: window >= 4 × scrape_interval.**
Scrape 15s hai → minimum window 1m, par practically `[5m]` use karo.
Window chhota = extrapolation noise aur khaali graphs.

**3. Extrapolation.** `rate()` window ke edges pe extrapolate karta hai, isliye
integer counter pe bhi fractional answer aa sakta hai — `increase()` 2.0001
de sakta hai jab actual 2 tha. Ye bug nahi hai, design hai.

### Golden rule — ye galti sabse common hai

```promql
# SAHI — pehle rate, phir sum
sum(rate(http_requests_total[5m])) by (service)

# GALAT — pehle sum, phir rate
rate(sum(http_requests_total)[5m:])
```

> **Kyun?** `sum()` ke baad series ki identity khatam ho jaati hai, to
> `rate()` ko pata hi nahi chalta ki kis series me counter reset hua. Ek
> service restart hui to poora graph galat ho jayega. **Always `rate()` inside,
> `sum()` outside.**

### Window rule ka asar — asli example

Mere lab me ek incident me `[5m]` window pe response-size p95 **96 KB** dikha,
jabki actual responses **52 MB** ke the — kyunki 5 minute me se 3 minute ka
healthy traffic majority tha. `[2m]` window pe wahi query ne sach dikhaya.

> **Interview me bolo:** "Window query ke meaning ka hissa hai. Incident ke
> time chhota window — jo abhi ho raha hai wo dikhna chahiye. Trend ke liye bada
> window — noise smooth ho jaata hai."

---

## 3. Aggregation — series kam karna

```promql
sum(rate(http_requests_total[5m]))                      # sab milake ek number
sum by (service) (rate(http_requests_total[5m]))        # per service
sum without (instance) (rate(http_requests_total[5m]))  # instance label hata do
```

| Operator | Kaam |
|---|---|
| `sum` | Jod do — rates, counts ke liye |
| `avg` | Average — ratios, percentages ke liye |
| `min` / `max` | Sabse kam / zyada |
| `count` | Kitni series hain (values ka sum nahi!) |
| `topk(5, ...)` / `bottomk(5, ...)` | Top/bottom 5 series |
| `quantile(0.95, ...)` | Series ke **across** quantile (histogram ka p95 nahi!) |
| `stddev` / `stdvar` | Spread |
| `group` | Sirf 1 value, labels ke liye |

### `by` vs `without`

```promql
sum by (service, status) (...)     # sirf ye labels rakho, baaki phenk do
sum without (instance, pod) (...)  # sirf ye labels phenko, baaki rakho
```

> **Production tip:** `without` zyada safe hai. Naya label add hua (jaise
> `region`) to `by` wali query use chup-chap ignore kar degi, `without` wali
> automatically include kar legi.

### Teen traps

```promql
count(up)                  # kitne targets hain
sum(up)                    # kitne UP hain (up = 1 ya 0)
count(up == 0) or vector(0)  # kitne DOWN hain, aur koi na ho to 0
```

Last wala important hai: `count(up == 0)` jab koi down nahi hota to
**empty result** deta hai, `0` nahi. Grafana stat panel "No data" dikhayega.
`or vector(0)` fallback zaroori hai.

---

## 4. Histograms — latency aur size

Histogram teen metrics deta hai:

```
http_request_duration_seconds_bucket{le="0.1"}   # cumulative count <= 0.1s
http_request_duration_seconds_sum                # total seconds
http_request_duration_seconds_count              # total requests
```

`_bucket` **cumulative** hai: `le="0.5"` ka count me `le="0.1"` wale bhi shaamil
hain. `le="+Inf"` = total count.

### p95 nikalna — ye query yaad kar lo

```promql
histogram_quantile(0.95,
  sum by (le) (rate(http_request_duration_seconds_bucket[5m]))
)
```

**Teen cheezein jo galat ho sakti hain:**

```promql
# GALAT — le label ko aggregate me nahi rakha
histogram_quantile(0.95, sum(rate(..._bucket[5m])))
# histogram_quantile ko le chahiye hi chahiye, warna NaN

# GALAT — rate ke bina
histogram_quantile(0.95, ..._bucket)
# process start se ka lifetime p95 milega, current nahi

# SAHI — per service breakdown
histogram_quantile(0.95, sum by (le, service) (rate(..._bucket[5m])))
```

### Average latency (p95 nahi, average)

```promql
rate(http_request_duration_seconds_sum[5m])
  / rate(http_request_duration_seconds_count[5m])
```

> **Interview me bolo:** "Average main dashboard pe nahi rakhta. 1000 requests
> 10ms ki aur 10 requests 10s ki — average 110ms dikhega, lagega sab theek hai,
> par 10 users ke liye site tooti hui hai. Tail matter karta hai, isliye p95/p99."

### Bucket interpolation — ye bolne se depth dikhti hai

`histogram_quantile()` **interpolation** hai, measurement nahi. Jis bucket me
quantile girta hai, uske andar linearly interpolate karta hai.

Mere lab me 52 MB ke response pe p95 ne **97 MB** dikhaya — kyunki top finite
bucket `1e8` thi aur samples `5e7`–`1e8` ke beech the.

Do nateeje:
1. **Buckets wahan dense rakho jahan threshold hai.** Mere latency buckets 0.5s
   ke aas-paas dense hain kyunki SLO wohi hai.
2. **Last finite bucket ke aage kuch measure nahi hota.** `+Inf` ka koi upper
   edge nahi, to quantile saturate ho jaata hai aur jhooth bolne lagta hai.

### Native histograms (naya, bonus point)

Prometheus 2.40+ me native histograms hain — buckets pre-defined nahi, exponential
auto-buckets. Kam cardinality, better accuracy. Abhi experimental hai par iska
naam lena strong signal hai.

---

## 5. Golden Signals — ready-made queries

Ye char hi poore monitoring ka base hain (Google SRE book).

```promql
# 1. TRAFFIC — kitna load
sum by (service) (rate(http_requests_total{route!~"/health|/ready|/metrics"}[5m]))

# 2. ERRORS — ratio, count nahi
sum by (service) (rate(http_requests_total{status=~"5..",route!~"/health"}[5m]))
  /
sum by (service) (rate(http_requests_total{route!~"/health"}[5m]))

# 3. LATENCY — p95
histogram_quantile(0.95,
  sum by (le, service) (rate(http_request_duration_seconds_bucket[5m])))

# 4. SATURATION — resource kitna bhara hai
db_pool_connections_in_use / db_pool_connections_max
http_requests_inflight
1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)
```

**Do baatein jo interviewer notice karega:**

1. **`route!~"/health|/ready|/metrics"` — probes exclude karna.** Har service pe
   health probe 15 second me chalta hai. Include kar diya to wo hi tumhara
   zyadatar traffic ban jaata hai aur asli endpoints ke percentiles flat ho
   jaate hain.
2. **Errors ratio me, count me nahi.** "50 errors" ka koi matlab nahi — 100
   requests me se the ya 100,000 me se?

### Paanchva signal jo log nahi dekhte: **response size**

```promql
histogram_quantile(0.95,
  sum by (le, service, route) (rate(http_response_size_bytes_bucket[5m])))
```

> Mera asli incident: screen slow tha, CPU idle, DB idle, errors zero. API poora
> order history ek 40–50 MB JSON me bhej rahi thi. Server ko koi dikkat nahi
> thi — browser mar raha tha. **Latency aur error rate dono normal dikh rahe the.
> Sirf response size ne pakda.**

---

## 6. Vector matching — do metrics ko jodna

Default **one-to-one**: dono side ke labels exactly match hone chahiye.

```promql
# labels same hain to seedha
db_pool_connections_in_use / db_pool_connections_max
```

Labels match nahi karte? `on` / `ignoring` use karo:

```promql
# sirf service label pe match karo, baaki ignore
sum by (service) (rate(errors_total[5m]))
  / on (service)
sum by (service) (rate(requests_total[5m]))

# instance label ignore karke match karo
metric_a / ignoring (instance) metric_b
```

### `group_left` / `group_right` — many-to-one

Ye **interview ka favourite** hai. Jab ek side pe zyada series hain:

```promql
# har container ki memory, uske limit se divide — limit me kam labels hain
sum by (service) (docker_container_memory_bytes)
  / on (service) group_left
sum by (service) (docker_container_memory_limit_bytes)
```

**Classic use case — info metric se label uthana:**

```promql
# app_build_info me version label hai, metrics me nahi
sum by (service) (rate(http_requests_total[5m]))
  * on (service) group_left (version)
app_build_info
```

> **Interview answer:** "`group_left` ka matlab hai left side pe many hain,
> right side pe one. Jo extra labels chahiye wo `group_left(label1, label2)` ke
> brackets me likhte hain. Ye mainly info/metadata metrics se label join karne
> ke liye use hota hai — jaise `kube_pod_labels` ya `app_build_info`."

### `or` / `and` / `unless` — set operators

```promql
up == 0 or vector(0)              # fallback value
metric_a and metric_b             # a ki values, sirf jahan b exist karta hai
metric_a unless metric_b          # a ki values, jahan b exist NAHI karta
```

`unless` bahut useful hai: "jo pods running hain par ready nahi hain".

---

## 7. Absence pe alert — **ye poocha jaata hai aur log fail hote hain**

Sabse khatarnak outage wo hai jisme **kuch nahi hota**. Scheduler band ho gaya:
koi error nahi, koi traffic nahi, koi log nahi. Alert karne ke liye kuch hi nahi.

```promql
# 1. Target hi gaayab — metric exist nahi karta
absent(up{job="orders"})                  # 1 agar series hi nahi hai
absent_over_time(up{job="orders"}[10m])   # 10 min se nahi dikha

# 2. Target hai par down hai
up{job="orders"} == 0

# 3. Job chal raha hai ya nahi — SABSE USEFUL
time() - job_last_success_timestamp_seconds{job="sla_scan"} > 300

# 4. Counter aage badh raha hai ya nahi
rate(job_runs_total{job="sla_scan"}[30m]) == 0

# 5. Process restart ho raha hai
changes(process_start_time_seconds[1h]) > 2
resets(http_requests_total[1h]) > 2
```

> **Interview answer (ye yaad karlo):** "Main 'last successful run ka age' metric
> export karta hoon — `job_last_success_timestamp_seconds`. Phir alert hai
> `time() - job_last_success > 5 * expected_interval`. Error rate pe alert karne
> se silent scheduler failure kabhi nahi pakdega, kyunki errors hi nahi aate.
> Absence pe alert karna padta hai, presence pe nahi."

**`absent()` vs `absent_over_time()`:** `absent()` abhi dekhta hai — ek scrape
miss hua to false positive. `absent_over_time(...[10m])` poore window me dekhta
hai, isliye production me wahi use karo.

---

## 8. Prediction aur trend — static threshold se behtar

```promql
# 4 ghante me disk bhar jayegi?
predict_linear(node_filesystem_avail_bytes[6h], 4 * 3600) < 0

# kitne ghante bache hain
node_filesystem_avail_bytes
  / clamp_min(-deriv(node_filesystem_avail_bytes[6h]), 1) / 3600

# memory leak — per second growth
deriv(process_resident_memory_bytes[30m]) > 0

# window me kitna change hua (gauge ke liye, counter nahi)
delta(node_memory_MemAvailable_bytes[1h])
```

| Function | Kiske liye | Note |
|---|---|---|
| `predict_linear(v[d], t)` | Gauge | Linear regression, `t` second aage |
| `deriv(v[d])` | Gauge | Per-second derivative |
| `delta(v[d])` | Gauge | First aur last ka farak |
| `increase(v[d])` | **Counter** | Reset handle karta hai |

> **Interview answer:** "Disk pe static threshold (85%) do tarah se galat hota
> hai — jo disk 1 saal se 86% pe khada hai, uska alert noise hai; aur jo 60% se
> tezi se gir rahi hai, wo bada problem hai par alert nahi karegi.
> `predict_linear` rate-of-change dekhta hai, to alert tab aata hai jab actually
> kuch karna hai."

---

## 9. Subqueries

Range vector ke upar range vector.

```promql
# last 1 hour me rate ka maximum
max_over_time(  rate(http_requests_total[5m])[1h:1m]  )
#               └── inner query ──────────┘ └─ range : step ─┘
```

Syntax: `<instant-query>[<range>:<step>]`

```promql
# last 24h me p95 kitna peak gaya
max_over_time(
  histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))[24h:5m]
)

# error rate 5 min se continuously 5% ke upar hai?
min_over_time( (sum(rate(errors[5m])) / sum(rate(total[5m])))[5m:30s] ) > 0.05
```

> **Warning jo bolni chahiye:** "Subqueries mehnge hain — inner query har step pe
> chalti hai. Jo subquery dashboard pe baar-baar chal rahi ho, usko recording
> rule bana dena chahiye."

---

## 10. Recording rules aur Alert rules

### Recording rule — mehngi query ko pre-compute karna

```yaml
groups:
  - name: service_slos
    interval: 30s
    rules:
      - record: service:request_rate5m
        expr: sum by (service) (rate(http_requests_total[5m]))

      - record: service:error_ratio5m
        expr: |
          sum by (service) (rate(http_requests_total{status=~"5.."}[5m]))
            / sum by (service) (rate(http_requests_total[5m]))
```

**Naming convention:** `level:metric:operation` — `service:error_ratio5m`.
Colon sirf recording rules me use hota hai, raw metrics me kabhi nahi. Isse
dekhte hi pata chal jaata hai ki ye derived metric hai.

### Alert rule

```yaml
      - alert: HighErrorRate
        expr: service:error_ratio5m > 0.05
        for: 5m
        labels:
          severity: critical
          team: platform
        annotations:
          summary: "{{ $labels.service }} ka error rate {{ $value | humanizePercentage }} hai"
          description: "5 minute se 5xx ratio 5% ke upar hai."
          runbook_url: "https://runbooks/high-error-rate"
```

**`for: 5m` kya karta hai:** condition 5 minute tak continuously sach rahni
chahiye tab alert `firing` hoga. Us beech me state `pending` hoti hai. Ye
flapping rokta hai — ek spike se page nahi aayega.

> **Interview me bolo:** "`for` duration aur alert window dono tune karne padte
> hain. Zyada chhota = noisy pages, log alerts ignore karne lagte hain. Zyada
> bada = outage detect hone me der. Main critical ke liye 2–5 min aur warning
> ke liye 10–15 min rakhta hoon."

### Multi-window burn rate (SLO alerting) — senior-level answer

```promql
# fast burn: 1 ghante me 14.4x error budget jal raha hai
(
  sum(rate(http_requests_total{status=~"5.."}[1h])) / sum(rate(http_requests_total[1h]))
) > 14.4 * 0.001
and
(
  sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))
) > 14.4 * 0.001
```

> Do window `and` se jodte hain — bada window confirm karta hai ki problem asli
> hai, chhota window confirm karta hai ki **abhi bhi** chal raha hai. Isse
> recovered incident ka alert firing nahi rehta.

---

## 11. Useful functions — quick table

```promql
clamp_min(x, 0)        clamp_max(x, 100)     # range me baandho
round(x, 0.01)         ceil(x)   floor(x)   abs(x)
sort(x)                sort_desc(x)
vector(0)              # scalar ko instant vector banao (fallback ke liye)
scalar(x)              # single-series vector ko scalar banao
timestamp(x)           # sample ka timestamp
time()                 # abhi ka unix time (query evaluation time)

# window me statistics (range vector lete hain)
avg_over_time(x[1h])   max_over_time(x[1h])    min_over_time(x[1h])
sum_over_time(x[1h])   count_over_time(x[1h])  stddev_over_time(x[1h])
last_over_time(x[1h])  present_over_time(x[1h])
quantile_over_time(0.95, x[1h])

# label manipulation
label_replace(up, "host", "$1", "instance", "([^:]+):.*")
label_join(up, "target", "/", "job", "instance")
```

**`clamp_min` ka asli use** — division by zero se bachna:

```promql
sum(rate(hits[5m])) / clamp_min(sum(rate(hits[5m])) + sum(rate(misses[5m])), 0.001)
```

Zero se divide karne pe `NaN` aata hai aur Grafana use drop kar deta hai — panel
khaali dikhta hai, lagta hai monitoring hi nahi hai.

**Availability nikalna** — `avg_over_time` gauge pe:

```promql
avg(avg_over_time(probe_success[24h]))     # 24 ghante ka uptime fraction
```

> **Interview me bolo:** "Uptime number aisa hona chahiye ki tum window aur
> probe define kar sako. '99.9% uptime' bolne se pehle ye bata paana chahiye ki
> kaunsa probe tha, kis window pe, aur 'up' ka definition kya tha."

---

## 12. Top 12 traps — ye list ratt lo

| # | Trap | Sahi tareeka |
|---|---|---|
| 1 | `rate(sum(...))` | `sum(rate(...))` — rate andar, sum bahar |
| 2 | Counter ko seedha plot karna | `rate()` ya `increase()` lagao |
| 3 | Gauge pe `rate()` lagana | `deriv()` ya `delta()` use karo |
| 4 | `histogram_quantile` me `le` drop karna | `sum by (le, ...)` |
| 5 | `histogram_quantile` bina `rate()` | Lifetime p95 milega, current nahi |
| 6 | Window < 4x scrape interval | `[5m]` default rakho |
| 7 | Error **count** pe alert | Error **ratio** pe alert |
| 8 | Health/metrics routes include karna | `route!~"/health..."` se exclude karo |
| 9 | `count(up == 0)` jo empty deta hai | `or vector(0)` lagao |
| 10 | Zero se divide, khaali panel | `clamp_min(denominator, 0.001)` |
| 11 | High-cardinality label (user_id, URL, trace_id) | Route **template** use karo |
| 12 | Scrape config me wahi label jo app bhejta hai | Prometheus `exported_*` kar dega |

### Trap 12 detail me (strong answer banta hai)

Mera app har metric pe `service="orders"` label bhejta hai. Agar main scrape
config me bhi `service` label set kar deta, to Prometheus target ki value rakhta
aur app wali ko **`exported_service`** rename kar deta. Nateeja: saari dashboard
queries chup-chap kuch match nahi karti, aur **koi error nahi aata**.

> **Rule:** target `instance` ka owner hai, application `service` ka owner hai.
> (`honor_labels: true` se behaviour badalta hai; pushgateway aur federation me
> wohi chahiye hota hai.)

### Trap 11 detail me — cardinality

```
# GALAT — har order ka apna series
http_requests_total{path="/orders/48213"}

# SAHI — route template
http_requests_total{route="/orders/{id}"}
```

Cardinality = labels ke unique combinations ka product.
10 services x 5 methods x 20 routes x 8 statuses = 8,000 series. Theek hai.
Usme `user_id` add kiya (10,000 users) = 80,000,000 series. Prometheus mar gaya.

---

## 13. Blank panel debug karne ka checklist

Interviewer ye scenario deta hai: *"Grafana panel khaali hai. Kya karoge?"*
Order me bolo — ye structured thinking dikhata hai:

1. **Query sahi hai?** Grafana ke **Explore** me chalao. Wahan bhi khaali hai to
   panel ka issue nahi hai.
2. **Metric exist karta hai?** Metric name alone try karo, bina labels. Nahi
   mila to exporter/scrape ka issue. Mila to **labels galat hain**.
3. **Target up hai?** Prometheus, Status, Targets. `up` hai? `lastError` kya
   hai? Last scrape kab hua?
4. **Labels match kar rahe hain?** `{__name__="http_requests_total"}` chalao aur
   actual labels dekho. Yahan `exported_service` type rename pakda jaata hai.
5. **Time range?** Panel 1 hour dikha raha hai, data 3 ghante purana hai.
6. **Rate window bahut chhota?** `[30s]` with 15s scrape = 2 samples, kabhi
   khaali.
7. **Division by zero?** `NaN` ko Grafana drop karta hai. `clamp_min` lagao.
8. **Datasource sahi hai?** Panel galat Prometheus pe point kar raha ho.
9. **Zero vs empty?** `count(x == 0)` empty deta hai jab kuch zero nahi hai.
10. **Recording rule missing?** Query `service:error_ratio5m` use kar rahi hai
    par rule load nahi hua.

> **Closing line:** "Mere project me maine `promql_check.py` likha hai jo har
> dashboard ki query chalaata hai aur assert karta hai ki samples aa rahe hain.
> Kyunki khaali panel aur shaant system dekhne me ek jaise lagte hain, aur yahi
> monitoring ka sabse khatarnak failure mode hai: tumhe lagta hai coverage hai,
> par hai nahi."

---

## 14. LogQL (Loki) — 5 minute crash course

JD me Loki hai, to basics aane chahiye. LogQL = PromQL + log matching.

```logql
# 1. Stream select karo (labels se) — ye hamesha zaroori hai
{service="orders"}

# 2. Line filter
{service="orders"} |= "error"              # contains
{service="orders"} != "health"             # not contains
{service="orders"} |~ "timeout|refused"    # regex match
{service="orders"} !~ "debug"              # regex not match

# 3. Parse — structured logs se fields nikalo
{service="orders"} | json                           # JSON parse
{service="orders"} | json | status >= 500           # parsed field pe filter
{service="orders"} | logfmt | duration > 1s

# 4. Logs se metrics banao — PromQL jaisa
rate({service="orders"} |= "error" [5m])
sum by (service) (rate({job="apps"} | json | status >= 500 [5m]))

# p95 latency LOGS se, metrics ke bina
quantile_over_time(0.95,
  {service="orders"} | json | unwrap duration_ms [5m]
) by (route)
```

**Loki ke do aham concepts:**

1. **Labels index hote hain, log line nahi.** Isliye Loki sasta hai. Par iska
   matlab hai ki label cardinality yahan bhi maarti hai. `trace_id` ko label
   banaya to Loki khatam. Usko line me rakho aur `| json` se filter karo.
2. **Stream = labels ka unique combination.** PromQL ki series jaisa.

> **Interview answer:** "Loki aur Elasticsearch me fundamental farak ye hai ki
> Loki log content ko index nahi karta, sirf labels ko. Isse storage aur cost
> bahut kam ho jaata hai, lekin full-text search slow hota hai — query pehle
> label se stream chhota karti hai phir lines scan karti hai. ELK sab index
> karta hai, isliye search fast hai par storage aur cluster cost zyada."

---

## 15. TraceQL (Tempo) — basics

```traceql
{ name = "GET /orders" }                          # span name se
{ duration > 2s }                                 # slow spans
{ .service.name = "orders" && .http.status_code >= 500 }
{ .http.status_code = 500 } | count() > 2         # aggregate
{ resource.service.name = "payments" } >> { .db.system = "postgresql" }
```

`>>` descendant operator hai — "payments ke neeche kahin postgres call".

**Teen pillars ka relation — ye bolna chahiye:**

| Pillar | Kis sawaal ka jawab | Tool |
|---|---|---|
| **Metrics** | Kuch galat hai kya? Kitna? | Prometheus |
| **Logs** | Exactly kya hua? | Loki / ELK |
| **Traces** | Time kahan gaya? Kis service me? | Tempo |

> **Interview answer:** "Metrics se pata chalta hai ki p95 badh gaya. Logs se
> pata chalta hai ki kaunsa error aa raha hai. Trace se pata chalta hai ki
> 2 second me se 1.8 second kis downstream call me gaye. Teeno ko `trace_id`
> aur `request_id` se jodte hain — mere setup me gateway har request pe
> `x-request-id` banata hai aur downstream bhejta hai, to ek id se poori call
> chain Loki me mil jaati hai."

---

## 16. VictoriaMetrics / MetricsQL — farak

JD me VictoriaMetrics hai. Honestly bolo ki hands-on kam hai, par differences
pata hone chahiye:

- **Drop-in replacement** hai Prometheus ka — same PromQL, same remote-write,
  Grafana me `Prometheus` datasource type hi use hota hai.
- **MetricsQL** PromQL ka superset hai. Extra functions jaise `rollup_rate()`,
  `share_le_over_time()`, `median_over_time()`.
- **Ek practical difference:** MetricsQL me `rate()` ko range vector dena
  optional hai — `rate(metric)` chal jaata hai, wo automatically step use karta
  hai. PromQL me ye syntax error hai.
- **Kyun use karte hain:** kam RAM, better compression, horizontal scaling
  (vmcluster: vminsert / vmselect / vmstorage), aur `vmagent` ek lightweight
  scraper hai jo Prometheus se kam resource leta hai.
- **vmalert** alerting rules chalaata hai, Prometheus rule format compatible.

> **Honest answer:** "VictoriaMetrics pe mera production hands-on nahi hai, par
> architecture samajhta hoon — ye Prometheus-compatible TSDB hai jo long-term
> storage aur scale ke liye use hota hai, aur MetricsQL PromQL ka superset hai,
> to meri existing queries waise hi chalengi. Cluster components ke roles pata
> hain: vminsert, vmselect, vmstorage, vmagent, vmalert."

---

## 17. Scenario-based sawaal — PromQL ke saath

Ye section sabse important hai. Interviewer definition nahi poochega, scenario
dega. Har jawab ka **structure ek hi rakho**: pehle kya dekhunga, phir kaise
confirm karunga, phir fix.

### Q1. "API slow hai, par CPU aur memory normal hain. Kya karoge?"

```promql
# 1. latency confirm karo, aur kahan
histogram_quantile(0.95, sum by (le, service, route) (rate(http_request_duration_seconds_bucket[5m])))

# 2. time kahan ja raha hai — apna code ya downstream?
histogram_quantile(0.95, sum by (le, dependency) (rate(dependency_request_duration_seconds_bucket[5m])))

# 3. saturation — queue kahin hai?
http_requests_inflight
db_pool_connections_in_use / db_pool_connections_max

# 4. response size — ye sabse underrated check hai
histogram_quantile(0.95, sum by (le, route) (rate(http_response_size_bytes_bucket[5m])))
```

> "CPU normal hai iska matlab service **wait** kar rahi hai, **kaam** nahi kar
> rahi. To main teen cheezein dekhunga: downstream latency, pool saturation,
> aur payload size. Mere actual case me ye payload size tha — API 40–50 MB ka
> response bhej rahi thi, pagination nahi thi. Latency aur error rate dono
> normal dikh rahe the, sirf response-size metric ne pakda. Fix pagination tha,
> aur maine response size pe ek alert bhi add kiya."

### Q2. "Service down hai par koi alert nahi aaya. Kyun?"

Teen possibilities, order me bolo:

1. **Target hi gaayab ho gaya** — alert `up == 0` pe tha, par series exist hi
   nahi karti. Fix: `absent_over_time(up{job="x"}[10m])`.
2. **`for` duration bahut lamba** — 15 min tha, service 10 min down rahi.
3. **Alertmanager me inhibit/silence lagi thi**, ya route galat tha.

```promql
absent_over_time(up{job="orders"}[10m])     # target gaayab
up == 0                                      # target down
changes(process_start_time_seconds[1h]) > 2  # restart loop
```

### Q3. "Scheduler chal raha hai ya nahi, ye kaise monitor karoge?"

> "Error rate pe alert karne se ye kabhi nahi pakdega, kyunki scheduler band
> hone pe errors hi nahi aate — kuch nahi aata. Main
> `job_last_success_timestamp_seconds` export karta hoon aur alert karta hoon:"

```promql
time() - job_last_success_timestamp_seconds{job="sla_scan"} > 300
```

> "Tick 60 second ka hai, to 300 second ka threshold 5 missed runs hai. Ye
> 'absence pe alert' pattern hai — presence pe nahi."

### Q4. "Ek service pe 5xx aa rahe hain par usme koi deploy nahi hua. Kya karoge?"

> "Jo service badli nahi, usme problem aane ka matlab hai ki uske **around**
> kuch badla hai. Main poochta hoon: is database pe aur kaun likhta hai?"

```promql
pg_blocking_blocked_sessions > 0            # koi lock hold kar raha hai
pg_activity_states_idle_in_transaction > 0   # koi transaction kholke baith gaya
pg_locks_count{mode="ExclusiveLock"}
```

```sql
-- aur DB me seedha
SELECT pid, state, wait_event, pg_blocking_pids(pid), left(query,80),
       now() - query_start AS running_for
FROM pg_stat_activity
WHERE cardinality(pg_blocking_pids(pid)) > 0;
```

> "Mera asli incident exactly ye tha. Orders API burst me lock timeout de rahi
> thi, deploy koi nahi hua tha. Cause ek doosra backend tha jo wahi Postgres
> share karta tha aur reporting job me `orders` pe row locks hold karke
> aggregate chala raha tha. Do alag codebase, ek database, aur koi shared
> on-call view nahi. Fix: job ko off-peak shift kiya, lock-free aggregate
> (read replica / snapshot) banaya, aur `pg_blocking_blocked_sessions` pe alert
> lagaya taaki next time 2 second me pata chale."

### Q5. "Memory leak kaise pakdoge, aur kill hone se pehle alert kaise?"

```promql
# growth rate
deriv(process_resident_memory_bytes[30m]) > 0

# limit ke kitna kareeb
docker_container_memory_bytes / docker_container_memory_limit_bytes > 0.9

# 4 ghante me limit cross karega?
predict_linear(process_resident_memory_bytes[1h], 4*3600)
  > on(service) group_left docker_container_memory_limit_bytes
```

> "Static threshold leak ke liye kaam nahi karta — tumhe pata chalta hai jab
> already 95% pe ho. `predict_linear` se 4 ghante pehle pata chal jaata hai, aur
> `increase(container_restart_count[1h])` se confirm hota hai ki OOM kill ho raha
> hai ya nahi."

### Q6. "Disk full hone wali hai. Kis threshold pe alert karoge?"

> "Static percentage pe nahi. 85% pe baitha disk jo 1 saal se wahi hai, wo noise
> hai. 60% pe disk jo tezi se gir rahi hai, wo asli problem hai."

```promql
predict_linear(node_filesystem_avail_bytes{fstype!~"tmpfs|overlay"}[6h], 4*3600) < 0
```

> "Aur fir box pe: `df -h`, `du -sh /* | sort -h`, aur `lsof +L1` — kyunki kabhi
> kabhi file delete ho gayi hoti hai par process ne handle khula rakha hai, to
> `du` kuch nahi dikhata aur `df` full dikhata hai."

### Q7. "Dashboard sab green hai, par users complain kar rahe hain."

> "Matlab main galat jagah se dekh raha hoon. Sab white-box metrics hain — service
> apne baare me bata rahi hai. Main black-box check karunga:"

```promql
probe_success{job="blackbox-http"} == 0            # bahar se reachable hai?
avg(app_ready) vs avg(probe_success)               # dono diverge kar rahe hain?
rate(nginx_connections_accepted[5m]) - rate(nginx_connections_handled[5m])  # nginx drop kar raha hai?
probe_ssl_earliest_cert_expiry - time()            # cert expire ho gaya?
```

> "Service perfectly healthy report kar sakti hai jab DNS, nginx ya network use
> unreachable bana de — sirf black-box probe notice karta hai. Aur nginx ka
> `accepted - handled` wo requests dikhata hai jo application tak **pahunchi hi
> nahi** — wo application metrics me kabhi nahi aayengi."

### Q8. "Alerts bahut aa rahe hain, log ignore karne lage hain. Kya karoge?"

> "Alert fatigue ek real outage se zyada khatarnak hai, kyunki asli alert bhi
> ignore ho jaata hai. Main char cheezein karunga:"

1. **Measure karo pehle** — kaunsa rule noisy hai:
   ```promql
   sort_desc(sum by (alertname) (increase(ALERTS_FOR_STATE[7d])))
   ```
2. **Count se ratio pe shift karo** — `errors > 10` ki jagah `error_ratio > 0.05`.
3. **`for` duration badhao** — spike pe page nahi, sustained problem pe page.
4. **Symptom pe alert karo, cause pe nahi** — "users ko 5xx mil rahe hain" ek
   alert; "CPU 80%" ek dashboard panel. Har cause ka apna alert banane se 1
   outage pe 15 pages aate hain.

> "Aur rule: jo alert actionable nahi hai, wo alert nahi hai. Agar page aane pe
> koi kuch nahi kar sakta, to use dashboard panel bana do."

### Q9. "Alert fire ho raha hai par problem khatam ho gayi hai."

> "Ye single-window alerting ka classic problem hai. `[1h]` window pe error
> ratio ab bhi high dikhega kyunki purana data window me hai. Fix hai
> multi-window: bada window confirm karta hai ki problem asli thi, chhota window
> confirm karta hai ki **abhi bhi** chal raha hai."

```promql
(sum(rate(errors[1h])) / sum(rate(total[1h])) > 0.05)
and
(sum(rate(errors[5m])) / sum(rate(total[5m])) > 0.05)
```

### Q10. "Prometheus ka memory bahut badh gaya hai. Kya karoge?"

```promql
# kitni series hain
prometheus_tsdb_head_series

# kaunsa metric sabse zyada series bana raha hai
topk(10, count by (__name__)({__name__=~".+"}))

# kaunsa job
topk(10, count by (job)({__name__=~".+"}))

# scrape failures
up == 0
scrape_samples_scraped > 10000
```

> "99% cases me ye cardinality explosion hota hai — kisi ne high-cardinality
> label add kar diya. `topk(10, count by (__name__)(...))` se metric mil jaata
> hai. Fix do tarah se: application me label hata do, ya scrape config me
> `metric_relabel_configs` se drop kar do. Prometheus me ye limits bhi lagti
> hain: `sample_limit` aur `label_limit` per scrape config."

### Q11. "Latency ka p50 normal hai par p99 bahut high hai. Kya matlab?"

> "Matlab **subset** of requests slow hai, sab nahi. Possible causes: ek
> particular route, ek particular tenant ka bada dataset, cold cache, GC pause,
> ya connection pool pe queueing. Main breakdown karunga:"

```promql
# kaunsa route
histogram_quantile(0.99, sum by (le, route) (rate(http_request_duration_seconds_bucket[5m])))
# distribution dekho — do bands hain to do populations hain
sum by (le) (rate(http_request_duration_seconds_bucket[5m]))   # heatmap pe
```

> "Heatmap pe do distinct bands dikhein to do populations hain — usually cache
> hit aur cache miss, ya fast path aur slow path. Agar p50 bhi badh gaya hota to
> problem systemic hoti: resource saturation ya downstream."

### Q12. "Kubernetes pod CrashLoopBackOff me hai. Debug karo."

```bash
kubectl get pods                                  # restart count aur age
kubectl describe pod <pod>                        # Events — OOMKilled? probe fail?
kubectl logs <pod> --previous                     # crash hone wale container ke logs
kubectl logs <pod> -c <init-container>            # init container fail hua?
kubectl get events --sort-by=.lastTimestamp
kubectl top pod                                   # resource usage
```

```promql
# PromQL side (kube-state-metrics)
kube_pod_container_status_restarts_total
sum by (pod) (increase(kube_pod_container_status_restarts_total[1h])) > 3
kube_pod_container_status_last_terminated_reason{reason="OOMKilled"}
kube_pod_status_phase{phase="Pending"}
```

> "`--previous` sabse important flag hai — current container abhi start hua hai,
> jo mara wo previous tha. Aur `describe` ke Events me OOMKilled, ImagePullBackOff
> aur failed probes teeno dikh jaate hain. Common causes order me: config/secret
> missing, OOM (limit bahut kam), liveness probe ka timeout bahut aggressive,
> aur dependency jo start pe available nahi thi."

### Q13. "Liveness aur readiness probe me farak? Galat use karne se kya hota hai?"

> "**Liveness** ka matlab 'mujhe restart karo'. **Readiness** ka matlab 'mujhe
> traffic na bhejo, par zinda hoon'. Galti ye hoti hai ki liveness probe me
> database check daal dete hain — phir DB 30 second ke liye slow hui to
> Kubernetes **saare** pods restart kar deta, jabki unme kuch galat nahi tha.
> Us restart se DB pe reconnection storm aata hai aur outage lamba ho jaata hai."

> "Mere lab me ye bilkul isi tarah hua — watchdog `/health` fail hone pe restart
> karta hai aur `/ready` fail hone pe **nahi**. Ek slow endpoint ne event loop
> block kiya, `/health` timeout hua, aur watchdog ne healthy service restart kar
> di. Monitoring ne outage badtar kar diya. Isliye liveness cheap aur
> dependency-free honi chahiye, aur dependency checks readiness me jaane
> chahiye."

---

## 18. Tumhare project ki queries — ye bolna hai

Jab poochein "tumne kya monitor kiya", general baat nahi karo. Ye teen metrics
bolo jo off-the-shelf exporters nahi dete, aur batao **kyun** banaye:

| Metric | Kyun banaya | Query |
|---|---|---|
| `http_response_size_bytes` | Slow screen, CPU idle, DB idle, errors zero. Sirf isne pakda. | `histogram_quantile(0.95, sum by (le,route) (rate(http_response_size_bytes_bucket[5m])))` |
| `pg_blocking_blocked_sessions` | Doosre backend ka scheduler lock hold kar raha tha. Isse 2 second me diagnosis. | `pg_blocking_blocked_sessions > 0` |
| `job_last_success_timestamp_seconds` | Scheduler band hone pe koi error nahi aata. Absence pe alert. | `time() - job_last_success_timestamp_seconds > 300` |

Aur ye line ready rakho:

> "Mere paas 12 Python services ka ek monitoring lab hai jisme Prometheus ke 40
> targets, 6 Grafana dashboards as code, aur 12 breakable scenarios hain. Saare
> dashboards ek Python script se generate hote hain, aur ek `promql_check.py`
> hai jo assert karta hai ki har panel ki query actually data return kar rahi hai
> — kyunki khaali panel aur shaant system dekhne me ek jaise lagte hain."

### Ek honest, strong line gaps ke liye

> "Grafana, Prometheus, Linux, Docker aur Python automation pe mera hands-on hai.
> Loki aur Tempo pe query language aur architecture samajhta hoon, lab me use
> kiya hai. VictoriaMetrics aur OpenSearch pe production hands-on nahi hai, par
> VictoriaMetrics Prometheus-compatible hai to meri PromQL waise hi chalegi, aur
> OpenSearch Elasticsearch ka fork hai jahan mera ELK ka kaam transfer hota hai."

Gaps chhupane se zyada nuksaan hota hai. Jo aata hai usko depth me bolo, jo nahi
aata usko seedha bolo aur batao ki transfer kaise hoga.

---

## 19. Rapid fire — ek line ke jawab

| Sawaal | Jawab |
|---|---|
| Prometheus pull ya push? | **Pull.** Push ke liye Pushgateway (sirf batch jobs ke liye) |
| Service discovery kaise? | `static_configs`, `file_sd`, `kubernetes_sd`, `dns_sd`, `docker_sd` |
| `relabel_configs` vs `metric_relabel_configs`? | Pehla **scrape se pehle** target pe, doosra **scrape ke baad** samples pe |
| Default scrape interval? | 1m (production me 15s–30s rakhte hain) |
| Data kahan store hota hai? | Local TSDB, 2-hour blocks, WAL ke saath. Default retention 15d |
| HA kaise? | Do identical Prometheus, Alertmanager cluster dedupe karta hai. Long-term ke liye Thanos / Mimir / VictoriaMetrics |
| Alertmanager kya karta hai? | Grouping, inhibition, silencing, routing, dedupe |
| `inhibit_rules`? | Bade alert ke firing hone pe chhote alerts suppress — node down hai to uske saare service alerts dabao |
| Exporter kya hai? | Jo system Prometheus format nahi bolta, uska translator |
| `up` metric kahan se aata hai? | Prometheus khud generate karta hai, har scrape pe 1/0 |
| Grafana variable kaise? | `label_values(metric, label)` ya `query_result(...)` |
| Dashboard version control? | JSON provisioning, `/etc/grafana/provisioning/dashboards` |
| Grafana datasource as code? | `provisioning/datasources/*.yml` — aur `uid` fix rakho, warna dashboards toot jaate hain |
| Grafana alerting vs Prometheus alerting? | Grafana unified alerting multi-datasource hai; Prometheus rules PromQL-native aur Alertmanager ke saath — infra ke liye Prometheus side better |
| Histogram vs Summary? | Histogram ke buckets aggregate ho sakte hain, Summary ke quantiles nahi. Multi-instance me Histogram |
| Blackbox exporter kyun? | White-box service ki self-report hai, black-box bahar se reachability — dono chahiye |
| Staleness? | Target gaayab hone pe Prometheus 5 min baad series ko stale mark karta hai |
| Remote write kyun? | Long-term storage aur central aggregation (Thanos, Mimir, VictoriaMetrics, Grafana Cloud) |

---

## 20. Interview se 10 minute pehle — sirf ye padho

1. `sum(rate(x[5m]))` — **rate andar, sum bahar.** Kabhi ulta nahi.
2. `histogram_quantile(0.95, sum by (le) (rate(x_bucket[5m])))` — **`le` chahiye.**
3. Errors **ratio** me, count me nahi. Health routes **exclude** karo.
4. Absence pe alert: `time() - job_last_success > 5 * interval`.
5. Disk/memory pe `predict_linear`, static threshold nahi.
6. Liveness = "restart me", readiness = "traffic na bhejo". DB check readiness me.
7. Cardinality: route template, kabhi user_id ya raw URL label nahi.
8. Scrape config me `service` label mat daalo — app already bhejta hai.
9. Khaali panel = Explore me query chalao, phir metric name alone, phir targets.
10. `window >= 4 x scrape_interval`.

**Aur mera incident wala jawab (ye ratt lo):**

> "Slow screen tha, CPU idle, DB idle, errors zero. Response-size metric ne pakda
> ki API 40–50 MB ka JSON bhej rahi thi — pagination nahi thi. Fix pagination
> tha, aur maine response size pe alert add kiya. Doosra incident: orders API
> burst me lock timeout de rahi thi bina kisi deploy ke — cause ek doosra backend
> tha jo wahi database share karta tha aur reporting job me row locks hold karta
> tha. Sabak: jo service break ho rahi hai aur badli nahi hai, uske datastore pe
> aur kaun baitha hai ye poochna chahiye."
