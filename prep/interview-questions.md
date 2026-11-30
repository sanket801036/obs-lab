# Interview question bank (Hinglish)

PromQL ke liye [promql-cheatsheet.md](promql-cheatsheet.md) dekho. Ye file
baaki rounds ke liye hai: Grafana admin, Linux, Docker/Kubernetes, Python aur
Bash automation, databases, ELK, REST/Git/CI-CD, incident management, AIOps,
HR round, aur 72 self-test questions.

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

---

## 21. Grafana — JD ki #1 mandatory skill

Ye section sabse zyada poocha jayega. "Strong hands-on Grafana administration,
dashboard development, alerting, and troubleshooting" — JD me literally likha hai.

### Architecture aur setup

| Sawaal | Jawab |
|---|---|
| Grafana data store kahan karta hai? | Grafana **koi metrics store nahi karta**. Wo query karta hai datasource se (Prometheus, Loki, Elasticsearch). Apni config — dashboards, users, alerts — SQLite me (default) ya MySQL/Postgres me rakhta hai |
| Production me SQLite kyun nahi? | HA nahi kar sakte — do Grafana instances ek SQLite file share nahi kar sakte. Postgres/MySQL backend use karte hain |
| Datasource as code kaise? | `/etc/grafana/provisioning/datasources/*.yml`. **`uid` fix rakho** — auto-generated uid pe dashboards container rebuild hone pe toot jaate hain |
| Dashboard as code kaise? | `provisioning/dashboards/*.yml` me ek provider jo ek folder path pe point karta hai; JSON files wahan rakho. `allowUiUpdates: true` se browser me edit kar sakte ho, par disk source of truth rehti hai |
| Dashboard ko UI me edit kiya, restart pe gayab — kyun? | File-provisioned dashboard hai. Disk wali file hi authority hai. JSON update karo ya UI se export karke commit karo |
| Grafana ko sub-path pe kaise chalate hain? | `GF_SERVER_ROOT_URL` aur `GF_SERVER_SERVE_FROM_SUB_PATH=true`, aur reverse proxy prefix forward kare |
| Users / permissions? | Org -> Teams -> Folders. Permission folder level pe deta hai, dashboard level pe nahi, warna manage karna mushkil ho jaata hai |
| Auth options? | Basic, LDAP/AD, OAuth (Google, GitHub, Azure AD), SAML (Enterprise), auth proxy, anonymous viewer |
| API key vs Service account? | API key deprecated hai. Ab **service account + token** use karte hain — role assign kar sakte ho aur rotate kar sakte ho |

### Dashboard development

| Sawaal | Jawab |
|---|---|
| Template variable kya hai? | Dropdown jo query me inject hoti hai. `label_values(up, job)` ya `query_result(...)`. Ek dashboard sab services ke liye kaam karta hai |
| Multi-value variable query me kaise? | `service=~"$service"` — regex matcher use karo, `=` nahi. Grafana multi-value ko `a|b|c` me expand karta hai |
| Repeat panel/row? | Panel ya row ko ek variable pe repeat kar sakte ho — har service ka apna panel auto-generate |
| Panel link / drilldown? | Panel ke Links me dashboard link, variables pass kar sakte ho — overview se drilldown pe le jaane ke liye |
| Transformations kab? | Jab query se data aa gaya par shape galat hai — join, organize (column rename/hide), group by, filter by value. Query ke baad, visualization se pehle |
| Annotation? | Timeline pe vertical marker — deployment, incident. Prometheus query se ya API se. Deploy marker lagane pe "ye deploy ke baad hua" turant dikh jaata hai |
| Legend me mean/max kaise? | Legend mode `table` + calcs `["mean","max"]` |
| `$__rate_interval` kya hai? | Grafana ka macro jo scrape interval aur panel width dono dekh ke safe rate window chunta hai. Hardcoded `[5m]` se behtar jab zoom karte ho |
| Grafana ke do macro jo pata hone chahiye | `$__interval` (panel resolution), `$__range` (visible time range), `$__rate_interval` (rate-safe window) |

### Alerting

| Sawaal | Jawab |
|---|---|
| Grafana alerting vs Prometheus alerting? | Grafana unified alerting **multi-datasource** hai (Loki, SQL, Elasticsearch pe bhi alert) aur UI me manage hota hai. Prometheus rules PromQL-native hain, Alertmanager ke saath — infra alerting ke liye wo better, kyunki rules Git me rehti hain aur Prometheus ke saath deploy hoti hain |
| Grafana alert rule ke parts? | Query -> Reduce (series ko ek value) -> Threshold -> Evaluate every X for Y -> Labels -> Notification policy |
| "Pending" state kya? | Condition sach ho gayi par `for` duration poori nahi hui. Flapping rokta hai |
| Contact point? | Email, Slack, PagerDuty, webhook, Teams. Notification policy label match karke route karti hai |
| Alert ka message me value kaise? | `{{ $value }}`, labels `{{ $labels.service }}`, aur `{{ $value | humanizePercentage }}` jaisi functions |
| No Data / Error ko kaise handle? | Rule me alag se set karte ho: No Data -> Alerting / NoData / OK. Scheduler-down type cases me No Data ko Alerting karna chahiye |
| Silence vs Mute timing? | Silence temporary hai (maintenance ke liye, manual). Mute timing recurring schedule hai (har raat 2-4 baje) |

### Troubleshooting

| Problem | Pehla check |
|---|---|
| Panel "No data" | Explore me query chalao; phir metric name alone; phir Prometheus Targets |
| Panel "N/A" ya khaali stat | Reduce option `lastNotNull` hai ya nahi; aur `count(x==0)` jaisi query empty de rahi hai — `or vector(0)` lagao |
| Dashboard bahut slow | Panel count, time range, aur query cost. Fix: recording rules, `$__rate_interval`, `max_data_points` kam, aur high-cardinality `by` clause hatao |
| Alert fire nahi hua | Rule state dekho (Normal/Pending/Alerting), `for` duration, evaluation interval, aur notification policy ka label match |
| Alert fire hua par email nahi aaya | Contact point test karo, Alertmanager/Grafana logs, SMTP config, aur silence check karo |
| "Datasource not found" dashboard import pe | Dashboard JSON me datasource `uid` hardcoded hai jo is instance pe exist nahi karta — provisioned uid fix rakho |
| Grafana khud down | `journalctl -u grafana-server -n 100`, `/var/log/grafana/grafana.log`, port 3000 pe `ss -tlnp`, aur config DB reachable hai kya |

---

## 22. Linux troubleshooting — command-level round

JD: "Good knowledge of Linux system administration and performance
troubleshooting." Ye round command-level hota hai. Har answer me **command
bolo, aur phir usme kya dekhoge wo bolo** — sirf command naam bolna kaafi nahi.

### Pehle 60 second ka triage — ye sequence ratt lo

```bash
uptime              # load average, kitne der se
free -h             # memory, available vs free
df -h               # disk full?
top -c              # kaun kha raha hai (-c = full command line)
dmesg -T | tail -30 # OOM kill? disk error? (-T = human timestamps)
systemctl --failed  # koi service down?
```

> **Interview me bolo:** "Main pehle ye paanch cheez dekhta hoon — load, memory,
> disk, top processes, aur kernel ring buffer. Isse 80% cases me direction mil
> jaati hai. `dmesg` important hai kyunki OOM kill aur disk error sirf wahan
> dikhte hain, application logs me nahi."

### CPU

| Sawaal | Jawab |
|---|---|
| Load average kya hai? | Runnable + uninterruptible (D state) tasks ka moving average. **Core count se compare karo** — 4 cores pe load 4 = fully busy, 8 = queue |
| Load high par CPU idle — kaise? | Linux pe I/O wait load me count hota hai. Matlab disk ya NFS pe block ho rahe ho. `iostat -x 1` me `%util` aur `await` dekho |
| `top` me kaunse columns? | `%CPU`, `%MEM`, `RES` (actual RAM), `S` (state: R running, D uninterruptible sleep, Z zombie), `TIME+` |
| CPU modes ka matlab? | `us` user code, `sy` kernel/syscalls, `wa` I/O wait, `si/hi` interrupts, `st` steal (hypervisor ne time liya — noisy neighbour) |
| Kaunsi thread CPU kha rahi hai? | `top -H -p <pid>`, phir `py-spy dump --pid <pid>` (Python) ya `jstack` (Java) |
| Process kya kar raha hai abhi? | `strace -p <pid> -c` (syscall summary), `cat /proc/<pid>/stack`, `perf top` |

### Memory

| Sawaal | Jawab |
|---|---|
| `free -h` me kya dekhte ho? | **`available`**, `free` nahi. Linux spare RAM ko page cache banata hai — `free` kam dikhega aur ye healthy hai |
| OOM kill confirm kaise? | `dmesg -T | grep -i -E "oom|killed process"`, ya `journalctl -k | grep -i oom`. Container me `docker inspect <c> --format '{{.State.OOMKilled}}'` |
| RSS vs VSZ? | RSS = actual physical RAM. VSZ = virtual address space (mapped files, reserved) — VSZ bada dikhna normal hai |
| Memory leak kaise confirm? | `ps -o pid,rss,cmd -p <pid>` baar-baar, ya RSS metric graph. Steady upward slope jo GC ke baad bhi na gire |
| Swap use ho raha hai, problem? | Thoda swap normal. `vmstat 1` me `si`/`so` columns continuously non-zero = active swapping = performance tabah |
| Cache drop karna chahiye? | Nahi. `echo 3 > /proc/sys/vm/drop_caches` ek diagnostic hack hai, fix nahi — kernel khud manage karta hai |

### Disk

| Sawaal | Jawab |
|---|---|
| Disk full, kya karoge? | `df -h` se filesystem, phir `du -sh /* 2>/dev/null | sort -h` se top-down drill |
| `df` full dikha raha hai par `du` kuch nahi — kyun? | File delete ho gayi par koi process handle khula rakha hai. `lsof +L1` se dhoondho, process restart karo. **Ye classic interview question hai** |
| Inode full? | `df -i`. Lakhon chhoti files (session files, cache) — space khaali hai par file ban nahi sakti |
| Disk slow hai kya? | `iostat -x 1` — `await` (avg wait ms) aur `%util`. `%util` 100 par `await` kam = fine; `await` high = problem |
| Kaun I/O kar raha hai? | `iotop -o`, ya `pidstat -d 1` |
| Log rotation? | `/etc/logrotate.d/`, `logrotate -d <config>` dry run. Docker me `max-size`/`max-file` log options |

### Network aur ports

| Sawaal | Jawab |
|---|---|
| Port pe kaun sun raha hai? | `ss -tlnp` (t=tcp, l=listening, n=numeric, p=process). `netstat` purana hai |
| "Connection refused" vs "timeout"? | **Refused** = kuch sun nahi raha ya RST bheja (process down, galat port). **Timeout** = packet gaya hi nahi (firewall drop, galat route, security group) |
| Service up hai par connect nahi ho raha | `ss -tlnp` me bind address dekho — `127.0.0.1:8000` sirf localhost se reachable hai, `0.0.0.0:8000` sab se |
| TIME_WAIT bahut? | `ss -tan state time-wait | wc -l`. Socket exhaustion — app side pe network error jaisa lagta hai |
| DNS issue confirm? | `dig +short <host>`, `getent hosts <host>` (ye `/etc/nsswitch.conf` follow karta hai, `dig` nahi), `/etc/resolv.conf` |
| Connectivity test bina curl? | `nc -zv host port`, `timeout 3 bash -c "</dev/tcp/host/port"` |
| MTU / packet loss? | `ping -c 20`, `mtr -r -c 20 <host>` |

### systemd aur logs

```bash
systemctl status nginx              # state, pid, recent log lines
systemctl list-units --failed       # kya toota hua hai
journalctl -u myapp -n 200 --no-pager
journalctl -u myapp --since "10 min ago" -p err
journalctl -u myapp -f              # follow
journalctl --disk-usage             # journal kitna le raha hai
systemctl cat myapp                 # effective unit file + drop-ins
systemctl show myapp -p Restart -p RestartSec
```

| Sawaal | Jawab |
|---|---|
| Service crash pe auto-restart? | Unit me `Restart=on-failure`, `RestartSec=5`, aur `StartLimitBurst`/`StartLimitIntervalSec` se restart loop pe rok |
| Restart loop ko kaise pakdoge? | `systemctl status` me "start request repeated too quickly", aur `NRestarts` property |
| `Type=simple` vs `notify` vs `forking`? | `simple` = process start hote hi ready maan liya. `notify` = app `sd_notify` se ready bolta hai (accurate). `forking` = daemonize karne wale purane apps |
| Unit edit kaise, overwrite ke bina? | `systemctl edit myapp` -> drop-in `/etc/systemd/system/myapp.service.d/override.conf`, phir `daemon-reload` |
| Boot pe enable? | `systemctl enable --now myapp` |

---

## 23. Docker aur Kubernetes

### Docker

```bash
docker ps -a                                   # exited containers bhi
docker logs --tail 200 -f <c>
docker logs <c> --since 10m
docker inspect <c> --format '{{.State.ExitCode}} {{.State.OOMKilled}} {{.RestartCount}}'
docker stats --no-stream                       # live CPU/mem per container
docker exec -it <c> sh                         # andar jao
docker top <c>                                 # andar ke processes, bina exec
docker system df                               # disk kahan ja raha hai
docker compose logs -f --tail 100 <svc>
```

| Sawaal | Jawab |
|---|---|
| Container exit code 137 ka matlab? | 128 + 9 = SIGKILL. Usually **OOM kill**. `docker inspect` me `OOMKilled: true` confirm karta hai |
| Exit code 143? | 128 + 15 = SIGTERM — graceful stop. Normal shutdown |
| Container restart loop debug? | `docker logs <c>` **purane** container ka log dikhata hai bhi; `--since` use karo. Phir exit code, phir memory limit, phir healthcheck |
| Image vs container? | Image read-only template (layers). Container = image + ek writable layer + runtime state |
| `CMD` vs `ENTRYPOINT`? | `ENTRYPOINT` fixed executable, `CMD` default arguments jo override ho sakte hain. Dono shell form me ho to signals process tak nahi pahunchte |
| Exec form kyun zaroori? | `CMD ["app"]` me PID 1 tumhara app hai aur SIGTERM milta hai. `CMD app` me shell PID 1 hai aur signal forward nahi karta — container 10s baad SIGKILL hota hai |
| Image chhoti kaise? | Multi-stage build, slim/alpine base, `--no-cache-dir`, layers combine, `.dockerignore` |
| Layer cache ka order? | Jo kam badalta hai pehle. `COPY requirements.txt` + install, phir `COPY . .` — warna har code change pe pip dobara chalta hai |
| Volume vs bind mount? | Volume Docker manage karta hai (portable, backup easy). Bind mount host path (dev me code mount karne ke liye) |
| Container ka DNS? | Compose network pe service naam se resolve hota hai. Embedded DNS `127.0.0.11` pe |
| Healthcheck ka faida? | `depends_on: condition: service_healthy`, aur orchestrator unhealthy container replace kar sakta hai |
| `docker logs` khaali hai par app chal raha hai | App stdout/stderr pe nahi, file me likh raha hai. Container me logs stdout pe jaane chahiye |
| Disk bhar gaya Docker se | `docker system df`, phir `docker system prune -a --volumes` (dhyan se — volumes data delete karega) |

### Kubernetes

```bash
kubectl get pods -o wide                       # node, IP, restarts
kubectl describe pod <pod>                     # EVENTS -- sabse important
kubectl logs <pod> --previous                  # jo container mara, uske logs
kubectl logs <pod> -c <container> -f
kubectl get events --sort-by=.lastTimestamp
kubectl top pod / kubectl top node
kubectl exec -it <pod> -- sh
kubectl rollout status deploy/<name>
kubectl rollout undo deploy/<name>
kubectl get deploy <name> -o yaml | less
```

| Pod state | Matlab aur pehla check |
|---|---|
| `CrashLoopBackOff` | Container start hoke mar raha hai. `logs --previous`, phir `describe` ke Events |
| `ImagePullBackOff` | Image naam galat, tag nahi hai, ya registry secret missing. `describe` me exact error |
| `Pending` | Scheduler jagah nahi de paa raha — resource requests bade, node selector/taint, ya PVC bound nahi. `describe` Events me reason |
| `OOMKilled` | Memory limit kam. `describe` me `Last State: Terminated, Reason: OOMKilled` |
| `CreateContainerConfigError` | ConfigMap ya Secret missing jo mount/env me chahiye |
| `Running` par ready 0/1 | Readiness probe fail — dependency down ya probe path/port galat |
| `Evicted` | Node pe disk/memory pressure |
| `Terminating` atka hua | Finalizer, ya graceful shutdown me hang. `--grace-period=0 --force` last resort |

| Sawaal | Jawab |
|---|---|
| Liveness vs readiness vs startup probe? | **Liveness** fail -> restart. **Readiness** fail -> Service endpoints se hata do (restart nahi). **Startup** -> slow-booting apps ke liye, jab tak ye pass na ho liveness paused rehti hai |
| Liveness me DB check kyun na daale? | DB 30s slow hui to **saare** pods restart ho jayenge, jabki unme kuch galat nahi tha — aur reconnection storm se outage lamba ho jayega. DB check readiness me |
| Requests vs limits? | `requests` scheduling aur guarantee ke liye. `limits` cap — memory limit cross = OOMKill, CPU limit cross = throttle (kill nahi) |
| CPU throttling kaise pakdoge? | `container_cpu_cfs_throttled_seconds_total` ka rate. Latency high par CPU limit ke neeche = throttling |
| QoS classes? | `Guaranteed` (requests==limits), `Burstable` (requests<limits), `BestEffort` (kuch nahi set) — eviction isi order me ulta hota hai |
| Service se pod tak traffic kaise? | Service -> Endpoints/EndpointSlice -> pod IPs. Readiness fail hone pe pod endpoint se hat jaata hai |
| ConfigMap change pe pod reload? | Env var se mounted ho to **nahi** — rollout chahiye. Volume se mounted file auto-update hoti hai (kuch delay ke saath) |
| kube-state-metrics vs metrics-server? | kube-state-metrics object **state** deta hai Prometheus ko (replicas, restarts, phase). metrics-server resource **usage** deta hai `kubectl top` aur HPA ke liye |
| Node not ready? | `kubectl describe node` me conditions — MemoryPressure, DiskPressure, kubelet heartbeat. Phir node pe `journalctl -u kubelet` |
| Rolling update safe kaise? | `maxUnavailable`/`maxSurge`, readiness probe sahi, `minReadySeconds`, aur `rollout undo` ready rakho |

---

## 24. Python aur Bash automation — code likhne wale sawaal

JD: "Develop automation solutions and operational tools using Python, Shell,
Bash, and PowerShell." Ye round me tumse **code likhwaya** jaayega. Ye char
patterns 90% cover karte hain.

### Q. "Ek health check script likho jo 10 services check kare aur fail pe alert bheje"

```python
#!/usr/bin/env python3
"""Health check with retries, a timeout, and one alert per transition."""
import smtplib
import sys
import time
from email.message import EmailMessage

import requests

SERVICES = {
    "orders":    "http://orders:8000/health",
    "payments":  "http://payments:8000/health",
}
TIMEOUT = 3
RETRIES = 3
BACKOFF = 1.5


def check(name: str, url: str) -> tuple[bool, str]:
    """True if healthy. Retries, because one dropped packet is not an outage."""
    last = ""
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(url, timeout=TIMEOUT)
            if r.status_code == 200:
                return True, "ok"
            last = f"HTTP {r.status_code}"
        except requests.Timeout:
            last = "timeout"
        except requests.ConnectionError as e:
            last = f"connection error: {e.__class__.__name__}"
        if attempt < RETRIES:
            time.sleep(BACKOFF ** attempt)   # exponential backoff
    return False, last


def alert(subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = "ops@example.com", "oncall@example.com", subject
    msg.set_content(body)
    with smtplib.SMTP("localhost", 25, timeout=10) as s:
        s.send_message(msg)


def main() -> int:
    failed = {}
    for name, url in SERVICES.items():
        ok, detail = check(name, url)
        print(f"{name:<12} {'OK' if ok else 'FAIL':<5} {detail}")
        if not ok:
            failed[name] = detail
    if failed:
        alert(
            f"[ALERT] {len(failed)} service(s) unhealthy",
            "\n".join(f"{n}: {d}" for n, d in failed.items()),
        )
    return 1 if failed else 0      # exit code, so cron/CI can act on it


if __name__ == "__main__":
    sys.exit(main())
```

> **Jo char cheezein bolni chahiye:** retries with backoff (ek dropped packet
> outage nahi hai), **timeout** har request pe (bina timeout script hang ho
> jaayegi aur cron instances jam honge), **exit code** (cron/CI usse act karta
> hai), aur alert me **detail** (sirf "down" se koi kuch nahi kar sakta).

### Q. "Bash me disk check karo aur 85% se upar pe alert"

```bash
#!/usr/bin/env bash
set -euo pipefail        # fail fast: error, undefined var, pipe failure

THRESHOLD=${THRESHOLD:-85}
HOSTNAME_S=$(hostname -s)
problems=()

# NR>1 skips the header; $5 is Use%, $6 is mount point
while read -r pct mount; do
  pct=${pct%\%}                         # trailing % hatao
  if (( pct >= THRESHOLD )); then
    problems+=("${mount} at ${pct}%")
  fi
done < <(df -hP --exclude-type=tmpfs --exclude-type=devtmpfs | awk 'NR>1 {print $5, $6}')

if (( ${#problems[@]} > 0 )); then
  printf 'DISK ALERT on %s\n' "$HOSTNAME_S"
  printf '  %s\n' "${problems[@]}"
  printf '%s\n' "${problems[@]}" \
    | mail -s "[DISK] ${HOSTNAME_S}: ${#problems[@]} filesystem(s) above ${THRESHOLD}%" oncall@example.com
  exit 1
fi

echo "all filesystems below ${THRESHOLD}%"
```

> **Bolne wali baatein:** `set -euo pipefail` (bina iske ek fail hui command
> ke baad script chalti rehti hai aur galat result deti hai), `df -P` (POSIX
> output — bina iske lambe device naam line wrap karte hain aur awk toot jaata
> hai), `< <(...)` process substitution (pipe me `while` subshell me chalta hai
> aur array bahar nahi dikhta — **ye classic bash bug hai**), aur `exit 1`.

### Q. "Log me errors dhoondho aur count karo, last 10 minute ka"

```bash
# plain text logs
journalctl -u myapp --since "10 min ago" -p err --no-pager | wc -l

# top error messages, grouped
journalctl -u myapp --since "1 hour ago" \
  | grep -oiE "(timeout|connection refused|deadlock|oom|500)" \
  | sort | uniq -c | sort -rn

# JSON logs -- jq, per-field
journalctl -u myapp --since "10 min ago" -o cat \
  | jq -r 'select(.level=="ERROR") | "\(.service) \(.error_type) \(.msg)"' \
  | sort | uniq -c | sort -rn | head

# nginx: top slow requests
awk '$NF > 1.0 {print $NF, $7}' /var/log/nginx/access.log | sort -rn | head -20
```

### Q. "Service down ho to restart karo, par infinite loop na ho"

```bash
#!/usr/bin/env bash
set -euo pipefail

SERVICE=myapp
STATE_FILE=/var/run/${SERVICE}-watchdog.count
COOLDOWN=300           # 5 min
MAX_RESTARTS=3

if systemctl is-active --quiet "$SERVICE"; then
  rm -f "$STATE_FILE"
  exit 0
fi

count=$(cat "$STATE_FILE" 2>/dev/null || echo 0)

# Restart ek fix nahi hai, time khareedna hai. Teen baar ke baad rukna aur
# insaan ko bulana zaroori hai -- warna watchdog khud outage ban jaata hai.
if (( count >= MAX_RESTARTS )); then
  logger -t watchdog "${SERVICE} failed ${count} times, NOT restarting, escalating"
  echo "${SERVICE} will not stay up after ${count} restarts. Needs a human." \
    | mail -s "[CRITICAL] ${SERVICE} restart limit reached" oncall@example.com
  exit 2
fi

logger -t watchdog "${SERVICE} down, restart attempt $((count + 1))"
systemctl restart "$SERVICE"
echo $((count + 1)) > "$STATE_FILE"
sleep "$COOLDOWN"
```

> **Interview me:** "Restart circuit breaker ke saath hona chahiye. Mere lab me
> watchdog ka threshold 3 failed probes hai aur per-service cooldown 120 second
> — aur ye readiness failure pe restart **nahi** karta, kyunki not-ready ka
> matlab 'traffic na bhejo' hai, 'maar do' nahi."

### Chhote sawaal

| Sawaal | Jawab |
|---|---|
| Python me REST API call, retry ke saath? | `requests` + `urllib3.util.retry.Retry` ko `HTTPAdapter` me mount karo, ya `tenacity` |
| Timeout kyun zaroori? | Default me `requests` **infinite** wait karta hai. Ek hung server tumhara script hamesha ke liye block kar dega |
| Bash me variable quote kyun? | `$var` unquoted word-split aur glob-expand hota hai. Space wale path pe script toot jaata hai. Always `"$var"` |
| `[[ ]]` vs `[ ]`? | `[[ ]]` bash builtin — regex (`=~`), no word splitting, safer. `[ ]` POSIX |
| Cron me script chal nahi rahi? | PATH minimal hota hai cron me — absolute paths use karo; `%` ko escape karo; stderr capture karo (`>> log 2>&1`); aur `crontab -l` user check karo |
| Cron overlap rokna? | `flock -n /var/lock/myjob.lock -c "script.sh"` |
| PowerShell equivalent? | `Invoke-RestMethod`, `Get-Service`/`Restart-Service`, `Get-WinEvent`, `Send-MailMessage`, `Get-PSDrive`/`Get-Volume` disk ke liye |

---

## 25. PostgreSQL / MySQL — monitoring ke angle se

JD: "Working knowledge of MySQL, PostgreSQL, or MongoDB." Tumse DBA banne ko
nahi bola — **slow query aur lock pakadna** aana chahiye.

### Teen queries jo ratt lo

```sql
-- 1. Abhi kya chal raha hai, aur kaun block hai
SELECT pid, usename, state, wait_event_type, wait_event,
       now() - query_start AS running_for,
       pg_blocking_pids(pid) AS blocked_by,
       left(query, 100) AS query
FROM pg_stat_activity
WHERE datname = current_database() AND pid <> pg_backend_pid()
ORDER BY running_for DESC NULLS LAST;

-- 2. Kaunsi query shape sabse mehngi hai
SELECT calls, round(total_exec_time) AS total_ms, round(mean_exec_time, 1) AS mean_ms,
       rows, left(query, 90) AS query
FROM pg_stat_statements
ORDER BY total_exec_time DESC LIMIT 10;

-- 3. Index use ho raha hai ya seq scan
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM orders WHERE status = 'pending';
```

| Sawaal | Jawab |
|---|---|
| Slow query kaise pakdoge? | `pg_stat_statements` (`total_exec_time` se sort — ek 50ms query jo 10,000 baar chale us 5s query se bura hai jo din me do baar chale). MySQL me slow query log + `pt-query-digest` |
| `log_min_duration_statement` | Postgres config — isse upar ki har query log hoti hai. Mere lab me 1000ms set hai |
| Lock contention kaise? | `pg_locks` + `pg_blocking_pids(pid)`. Mera asli incident: doosra backend reporting job me `SELECT ... FOR UPDATE` hold kar raha tha, orders ka write path lock timeout de raha tha |
| `idle in transaction` kyun khatarnak? | Session ne transaction khola aur chala gaya — locks aur snapshot hold karta hai, writers block hote hain aur **vacuum ruk jaata hai**. `idle_in_transaction_session_timeout` set karo |
| Connection exhaustion? | `pg_stat_database.numbackends` vs `max_connections`. Har service ka pool chhota rakho, aur PgBouncer use karo — Postgres ka har connection ek process hai |
| App slow par DB idle — kya? | Connection **pool** exhaustion. Requests pool pe queue kar rahi hain, DB tak pahunch hi nahi rahi. `db_pool_connections_in_use / max` dekho |
| `EXPLAIN` me kya dekhte ho? | `Seq Scan` bade table pe (missing index), `rows` estimate vs actual ka bada farak (stale stats -> `ANALYZE`), aur nested loop with high loops count |
| Index kab nahi banana? | Write-heavy table pe — har index insert/update ko slow karta hai. Aur low-cardinality column pe (boolean) index bekaar hai |
| Cache hit ratio? | `blks_hit / (blks_hit + blks_read)`. 0.99 se neeche matlab disk se padh raha hai — index missing ya `shared_buffers` chhota |
| Replication lag? | `pg_stat_replication` me `replay_lag`, ya `pg_last_xact_replay_timestamp()`. MySQL me `SHOW SLAVE STATUS` ka `Seconds_Behind_Master` |
| Deadlock? | Postgres khud detect karke ek transaction abort karta hai. `log_lock_waits=on` aur logs me "deadlock detected". Fix: locks consistent order me lo |
| MongoDB basics? | Document store, collection, `db.coll.find({}).explain("executionStats")`, `db.currentOp()` running ops ke liye, index `db.coll.createIndex()` |

---

## 26. ELK / OpenSearch / Kibana

| Sawaal | Jawab |
|---|---|
| ELK ke parts? | **Elasticsearch** store+search, **Logstash** ingest/transform, **Kibana** UI. Beats (Filebeat/Metricbeat) shippers |
| Logstash vs Filebeat? | Filebeat lightweight shipper hai (Go, kam RAM) — edge pe. Logstash heavy transform/enrich ke liye — central. Aaj zyadatar Filebeat -> Elasticsearch ingest pipeline |
| Index vs document vs shard? | Index = table jaisa. Document = ek JSON record. Shard = index ka physical piece (primary + replica), jo scaling deta hai |
| Shard count kaise chunte ho? | Shard ko 10-50 GB ke beech rakho. Zyada shards = overhead; kam = ek node pe load. Time-based indices (`logs-2026.11.29`) + ILM |
| ILM kya hai? | Index Lifecycle Management — hot -> warm -> cold -> delete. Purane logs sasti storage pe, phir auto-delete. Cost control ka main tool |
| Index template? | Naye index pe mappings/settings auto-apply. Bina iske field type galat infer ho jaata hai (number string ban jaata hai) |
| Mapping explosion? | Dynamic mapping har naye field pe field add karti hai — structured log me random keys daalne se index metadata phat jaata hai. Fix: `dynamic: strict` ya `false` |
| Yellow vs red cluster? | **Yellow** = primary shards ok, replica unassigned (single node pe normal). **Red** = koi primary unassigned, **data unavailable**. `GET _cluster/allocation/explain` se reason |
| Kibana me log search? | Discover me KQL: `service: orders and status >= 500`, `message: *timeout*`. Phir visualization/dashboard |
| Elasticsearch vs OpenSearch? | OpenSearch AWS ka fork hai ES 7.10 se (license change ke baad). API largely compatible; Kibana ka counterpart OpenSearch Dashboards |
| ELK vs Loki — kab kya? | ELK: full-text search, complex aggregation, compliance/audit. Loki: sasta, Prometheus jaisa label model, Grafana me metrics ke saath ek jagah. Loki log content index nahi karta — isliye sasta par full-text slow |
| Log volume kam kaise? | Sampling (debug logs drop), structured logging (kam bytes), ILM retention, aur third-party library log levels (`httpx` INFO pe 80 lines/min bhejta hai — mere lab me yahi hua) |

---

## 27. REST API, Git aur CI/CD

### REST API integration

| Sawaal | Jawab |
|---|---|
| Status codes jo pata hone chahiye | 200 ok, 201 created, 202 accepted, 204 no content; 400 bad request, 401 unauthenticated, 403 unauthorised, 404, 409 conflict, 422 validation, 429 rate limited; 500, 502 bad gateway, 503 unavailable, 504 gateway timeout |
| 401 vs 403? | **401** = tum kaun ho pata nahi (token missing/invalid). **403** = pata hai, par permission nahi |
| 502 vs 503 vs 504? | **502** proxy ko backend se galat response mila. **503** backend hi available nahi. **504** backend ne time pe jawab nahi diya |
| Idempotent methods? | GET, PUT, DELETE, HEAD idempotent. POST nahi — isliye POST retry karna khatarnak hai (double charge). Idempotency key use karte hain |
| Retry kis pe karoge? | Connection errors, timeouts, 429, 502/503/504. **500 pe retry mat karo** blindly, aur POST pe idempotency key ke bina kabhi nahi |
| Backoff? | Exponential + jitter. Bina jitter saare clients ek saath retry karte hain — thundering herd |
| Rate limit handle? | 429 ke saath `Retry-After` header dekho aur usko respect karo |
| Auth types? | API key (header), Bearer/JWT, Basic, OAuth2 client credentials, mTLS |
| Grafana API se dashboard? | `POST /api/dashboards/db` with JSON + Bearer token (service account). `GET /api/search`, `GET /api/health`, `POST /api/datasources` |
| Prometheus API? | `/api/v1/query`, `/api/v1/query_range`, `/api/v1/targets`, `/api/v1/rules`, `POST /-/reload` (needs `--web.enable-lifecycle`) |
| Alertmanager webhook ka shape? | JSON with `status`, `alerts[]`, har alert me `labels`, `annotations`, `startsAt`. Mere lab me notifications service ye receive karke email bhejti hai aur log line banati hai |
| Pagination? | Offset/limit ya cursor. **Cursor better** bade dataset pe — offset deep pages pe slow hota hai. Aur response pe **hard max limit** lagao, warna 40-50 MB response ban jaata hai (mera asli incident) |

### Git

| Sawaal | Jawab |
|---|---|
| merge vs rebase? | merge history preserve karta hai (merge commit), rebase linear banata hai. **Shared branch pe rebase mat karo** — history rewrite hoti hai |
| `reset` vs `revert`? | `reset` history badalta hai (local). `revert` ek naya commit banata hai jo change undo karta hai — **pushed commit ke liye yahi sahi hai** |
| cherry-pick? | Ek specific commit doosri branch pe uthana — hotfix backport ke liye |
| stash? | Kaam temporarily side me rakho: `git stash`, `git stash pop` |
| Conflict resolve? | File edit karo, `git add`, phir `git rebase --continue` / `git commit`. `git diff --name-only --diff-filter=U` se conflicted files |
| Branching strategy? | Trunk-based (short-lived branches, feature flags) ya GitFlow. Monitoring configs ke liye trunk-based + PR review |
| Secret galti se commit ho gaya? | Us secret ko **rotate** karo pehle — history se hatana kaafi nahi, wo already leak hai. Phir `git filter-repo` / BFG se history clean |

### CI/CD

| Sawaal | Jawab |
|---|---|
| Jenkins pipeline stages? | `agent`, `stages { stage('Build'){ steps { ... } } }`, `post { always/failure }`. Declarative pipeline Jenkinsfile me, repo ke saath version controlled |
| Jenkins credentials? | Credentials plugin + `withCredentials([...])`. Secret kabhi Jenkinsfile me plain nahi |
| GitHub Actions ke parts? | `on` (trigger), `jobs`, `runs-on`, `steps`, `uses` (action), `with` (inputs), `secrets.X`, `needs` (job dependency), matrix builds |
| Monitoring config ka CI kaisa? | `promtool check config prometheus.yml`, `promtool check rules rules/*.yml`, `promtool test rules` (unit tests for alerts!), `amtool check-config`, aur dashboard JSON validate. Phir deploy + `POST /-/reload` |
| `promtool test rules` kya hai? | Alert rules ka **unit test** — synthetic series do, assert karo ki alert fire hua ya nahi. Isse "alert likha tha par kabhi fire nahi hua" wala problem CI me pakda jaata hai |
| Pipeline me secrets? | Platform secret store (GitHub Secrets, Jenkins Credentials, Azure Key Vault). Log me mask, aur PR from fork pe expose nahi |
| Rollback strategy? | Immutable artifacts + `kubectl rollout undo` / previous image tag. `latest` tag kabhi production me nahi — rollback impossible ho jaata hai |
| Azure DevOps? | Pipelines (YAML, GitHub Actions jaisa), Repos, Boards, Artifacts. Concepts transfer hote hain — stages, jobs, tasks, variable groups, service connections |

---

## 28. Incident management aur RCA

### Incident ke dauraan ka structure — ye bolo

1. **Detect & acknowledge** — alert aaya, main owner hoon.
2. **Assess impact** — kitne users, kaunsa feature, kya data loss risk hai. Severity isse decide hoti hai, "kitna scary lag raha hai" se nahi.
3. **Stabilise first** — rollback, scale, feature flag off, traffic shift. **Mitigation pehle, diagnosis baad me.** Users ko intezaar nahi karana.
4. **Communicate** — status update fixed interval pe, business language me.
5. **Diagnose** — metrics, logs, traces, recent changes.
6. **Fix & verify** — metrics se confirm karo, "lagta hai theek ho gaya" se nahi.
7. **RCA + preventive action** — timeline, root cause, corrective + preventive, aur monitoring gap.

> **Sabse important line:** "Mitigation aur root cause alag cheez hain. Pehle
> bleeding roko — rollback ya restart. Root cause baad me, thanda dimaag se.
> Par restart ko fix mat likho — agar RCA me 'restarted the service' likha hai
> to wo RCA nahi hai."

### RCA document ka structure

| Section | Kya likhna hai |
|---|---|
| Summary | 2 line: kya toota, kitni der, kitna impact |
| Impact | Users affected, requests failed, duration, data loss (haan/nahi) |
| Timeline | UTC timestamps: first error, alert fired, ack, mitigation, resolved. Monitoring data se, yaad se nahi |
| Root cause | Actual technical cause. Agar "load badh gaya" likh rahe ho to wo trigger hai, cause nahi — cause wo hai jo load pe toot gaya |
| Detection | Alert se pata chala ya user se? **User se pata chala = monitoring gap, aur wo bhi ek action item hai** |
| Corrective action | Jo abhi kiya |
| Preventive action | Jo dobara na ho uske liye, owner aur date ke saath |
| Monitoring gap | Kaunsa alert hota to pehle pata chalta |

### Questions

| Sawaal | Jawab |
|---|---|
| Severity kaise decide? | Impact x scope. S1 = complete outage ya data loss. S2 = major feature down ya bada subset affected. S3 = degraded, workaround hai. S4 = cosmetic |
| MTTD / MTTA / MTTR? | Mean time to **detect** (monitoring kitna achha hai), **acknowledge** (on-call process), **resolve** (runbooks + tooling) |
| Blameless postmortem kyun? | Blame hone pe log detail chhupate hain, aur tum asli cause kabhi nahi jaan paate. System ne insaan ko galti karne diya — wo system ka design problem hai |
| "5 whys" ka example | Site down -> app crashed -> OOM -> memory leak in cache -> cache had no size limit -> **code review me resource limits ka checklist item nahi tha**. Asli fix last step pe hai |
| Runbook me kya hona chahiye? | Alert ka matlab, impact, pehle 3 checks (exact commands), mitigation steps, escalation contact, aur related dashboard ka link. Aise likho ki aadhi raat ko neend me padh ke follow kar sako |
| Alert aaya par kuch galat nahi tha | False positive. Threshold ya `for` duration tune karo, ya rule hi delete karo. Noisy alert asli alert se zyada khatarnak hai |
| Same incident teesri baar | Preventive action nahi hua. Permanent fix ka ticket priority ke saath, aur tab tak detection improve karo |
| On-call handover? | Open incidents, recent changes, kya watch karna hai, aur known-flaky cheezein |

---

## 29. AI-driven observability / AIOps — tumhara differentiator

JD ka last responsibility: "observability modernization initiatives leveraging
AI-driven analytics, anomaly detection, and intelligent incident management."
Ye wo jagah hai jahan tumhara MailFlow/Langfuse kaam alag dikhayega — **par
ek line clear rakho**: AI observability aur infrastructure observability alag
cheezein hain. Dono bolo, mila ke mat bolo.

| Sawaal | Jawab |
|---|---|
| AIOps ka asli matlab? | Operations data (metrics, logs, events, traces) pe ML lagana — anomaly detection, alert correlation/grouping, noise reduction, incident classification, aur predicted failures. Dashboards replace nahi karta, alert fatigue kam karta hai |
| Anomaly detection static threshold se behtar kyun? | Seasonal pattern. Raat 2 baje 10 req/s normal hai, dopahar 2 baje wahi 10 req/s ek outage hai. Static threshold dono me se ek case galat karega |
| Prometheus me simple anomaly detection? | `predict_linear` trend ke liye; week-over-week comparison `offset 7d` se: `rate(x[5m]) / rate(x[5m] offset 7d)` — ratio 1 se bahut door = anomaly. Aur `holt_winters` / `double_exponential_smoothing` smoothing ke liye |
| Alert correlation kya? | Ek root cause se 15 alerts aate hain. Correlation unko ek incident me group karta hai — time proximity, topology (service dependency graph), aur label overlap se. Alertmanager ka `group_by` iska simple version hai; `inhibit_rules` uska causal version |
| Log me AI kahan useful? | Clustering (hazaaron error lines ko 5 patterns me), summarisation (incident channel ka summary), classification (ye DB issue hai ya network), aur unseen-pattern detection (naya error jo pehle kabhi nahi dikha) |
| Tum ne AI ops me kya kiya? | "MailFlow me ek LLM pipeline hai jo roz 100+ emails summarise aur classify karti hai. Langfuse se **har step ka trace** hai — latency, token cost, failure. Provider failover hai, aur prompt change se pehle regression evals chalte hain. Matlab maine LLM system ko ek production service ki tarah monitor kiya hai, demo ki tarah nahi." |
| LLM observability me kya monitor karte ho? | Latency per step, token count aur cost, error/timeout rate per provider, output quality score (eval judges), refusal rate, aur prompt version — kyunki regression usually prompt change se aata hai |
| LLM ko incident response me kaise use karoge (honest answer)? | "Teen jagah jahan mujhe safe lagta hai: logs ka summarisation (10,000 lines -> 5 patterns), RCA draft banane me timeline assemble karna, aur runbook suggestion based on alert labels. Jahan main nahi use karunga: automated remediation action. Jab tak confidence measurable na ho, production me action LLM se nahi lena chahiye." |
| Risk kya hai AI ops me? | Hallucinated root cause jo team ko galat direction me le jaata hai. Isliye AI ka output **evidence ke saath** hona chahiye — kaunsi query, kaunsa log line. Mere lab me yahi principle hai: har claim ke peeche ek query hai jo chalayi ja sakti hai |

---

## 30. HR round aur jo sawaal TUM poochoge

### "Tell me about yourself" — 45 second version

> "Mere paas 3 saal ka experience hai Python services production me chalane ka
> Linux pe, aur unke around monitoring banane ka. Current role me main 10+
> Python services operate karta hoon — health checks, auto-restart watchdogs,
> Nginx with HTTPS, email alerting aur runbooks — aur automation Python, Bash
> aur PowerShell me likhta hoon.
>
> Do incidents jinpe mujhe sabse zyada seekhne ko mila: ek screen slow thi aur
> CPU, DB, errors sab normal the — API 40-50 MB ka response bhej rahi thi, aur
> response-size metric ne pakda; fix pagination tha. Doosra, orders API lock
> timeout de rahi thi bina kisi deploy ke — cause ek doosra backend tha jo wahi
> database share karta tha.
>
> Iske saath maine ek observability lab banaya hai — 12 Python services,
> Prometheus ke 40 targets, 6 Grafana dashboards code se generate hote hain,
> aur 12 failure scenarios jisme main RCA practice karta hoon. Aur AI side pe
> Langfuse se LLM pipelines ka tracing kiya hai.
>
> Is role me interest isliye hai ki ye chaar cheezein ek saath hain jo mujhe
> pasand hain: monitoring platforms, Linux troubleshooting, automation, aur AI
> ki taraf observability ka modernisation."

### "Why are you leaving?" / "Why this role?"

> "Mera kaam dhire-dhire development se operations aur monitoring ki taraf shift
> hua hai, aur mujhe wahi side zyada interesting lagta hai — production me kya
> ho raha hai, kyun ho raha hai. Is role me wo pura time ka kaam hai, aur ek
> bade scale pe. Full-stack background mere liye advantage hai: main application
> bhi likh sakta hoon, Linux pe chala bhi sakta hoon, monitor bhi kar sakta
> hoon, aur problem aane pe code level tak ja sakta hoon."

### "Your weakness?" — honest, aur gap ko strength me mod do

> "VictoriaMetrics aur OpenSearch pe mera production hands-on nahi hai. Main
> unke architecture aur query model samajhta hoon — VictoriaMetrics
> Prometheus-compatible hai to meri PromQL waise hi chalegi, aur OpenSearch
> Elasticsearch ka fork hai jahan mera ELK ka kaam transfer hota hai. Jo cheez
> main nahi jaanta usko main seedha bol deta hoon, kyunki monitoring me galat
> confidence se kaafi nuksaan hota hai."

### Behavioural — STAR format, aur asli example

| Sawaal | Kaunsa example use karo |
|---|---|
| "Tough problem you solved" | 40-50 MB response wala — kyunki saare obvious signals galat direction me point kar rahe the |
| "Worked with other teams" | Shared database scheduler wala — do codebase, ek DB, koi shared on-call view nahi |
| "Mistake you made" | Lab ka blocking Redis call — main async middleware me synchronous client call kar raha tha, p95 3-10 second ho gaya tha. Measure kiya, fix kiya, 137ms pe aaya, aur findings me likh diya |
| "Disagreement with a decision" | Watchdog ka probe timeout badhane wala argument — symptom chup karna vs asli fix (pagination) |
| "Pressure me kaam" | Incident during business hours, mitigation pehle phir RCA |

### Jo sawaal TUM poochoge — ye bahut matter karta hai

1. "Monitoring stack ka current scale kya hai — kitne services, kitni series, kaunsa TSDB? Prometheus pe hain ya VictoriaMetrics pe migrate ho rahe ho?"
2. "L2 ka on-call rotation kaisa hai, aur alert volume per shift roughly kitna hai?" — *ye question senior lagta hai, kyunki alert volume hi actual job quality batata hai*
3. "Dashboards aur alert rules version control me hain ya UI me manage hote hain?"
4. "AI-driven analytics ka part kis stage pe hai — exploration, POC, ya production me kuch chal raha hai?"
5. "Is role me pehle 90 din me success kaisa dikhega?"
6. "Team monitoring ko product ki tarah treat karti hai ya support function ki tarah?"

### Logistics

| Sawaal | Jawab |
|---|---|
| Notice period | Immediate / jo actual ho — honest bolo |
| Current CTC / expected | Market research karke range bolo, single number nahi. "Role ke scope ke hisaab se X se Y, aur package structure pe flexible hoon" |
| Relocation | Agar Pune/Bangalore chahiye to clear bolo |
| "3 years" ka calculation | Sep 2023 se ab tak — exact months ready rakho, kyunki interviewer calculate karta hai |

---

## 31. Self-test — 72 practice questions, bina answers

Ye drill hai. Rule ek hi: **zor se jawab bolo, pehle, phir section kholo.**
Mann me "pata hai" sochna aur bol pana do alag cheezein hain — interview me
dusri wali chahiye. Bracket me section number hai jahan answer hai.

### PromQL (sections 1-13)

1. Counter aur gauge me farak kya hai, aur query karne ka tareeka kaise badalta hai? [0]
2. `rate()`, `irate()` aur `increase()` — kab kaunsa? [2]
3. `rate(sum(x))` kyun galat hai? [2]
4. Service restart hone pe `rate()` negative kyun nahi deta? [2]
5. Rate window kitna rakhna chahiye aur kyun? [2]
6. `histogram_quantile` me `le` label drop kar diya to kya hoga? [4]
7. Histogram aur Summary me se multi-instance setup me kaunsa, aur kyun? [0]
8. Average latency dashboard pe kyun nahi rakhte? [4]
9. p95 52 MB ke response pe 97 MB kaise dikha? [4]
10. Char golden signals kaunse hain aur paanchva kya add karoge? [5]
11. Error rate ko count me nahi ratio me kyun alert karte hain? [5]
12. `/health` aur `/metrics` routes ko traffic panel se kyun exclude karte ho? [5]
13. `group_left` kab use karte hain? Ek example do. [6]
14. `on()` aur `ignoring()` me farak? [6]
15. Scheduler band ho gaya, koi error nahi — alert kaise karoge? [7]
16. `absent()` aur `absent_over_time()` me farak, aur production me kaunsa? [7]
17. Disk full hone pe static 85% threshold kyun bura hai? [8]
18. `predict_linear`, `deriv`, `delta`, `increase` — kaunsa kis metric type pe? [8]
19. Subquery syntax kya hai aur uska cost kya? [9]
20. Recording rule kab banate ho? Naming convention kya? [10]
21. `for: 5m` kya karta hai, aur usko tune kaise karte ho? [10]
22. Multi-window burn rate alert kyun, single window se kya problem? [10]
23. Zero se divide hone pe Grafana panel khaali kyun dikhta hai, fix? [11]
24. 24 ghante ka availability number kaise nikaloge? [11]
25. Cardinality explosion kya hai, aur usko kaise pakdoge? [12, 10]
26. Scrape config me `service` label daalne se kya hota hai? [12]
27. Grafana panel khaali hai — tumhare pehle paanch step? [13]

### Grafana (section 21)

28. Grafana metrics store karta hai? Uska apna data kahan rehta hai?
29. Production HA me SQLite kyun nahi chalega?
30. Datasource `uid` fix rakhna kyun zaroori hai?
31. UI me dashboard edit kiya, restart pe gayab — kyun?
32. Template variable multi-value ke saath query me kya likhoge?
33. `$__rate_interval` kya hai aur hardcoded `[5m]` se behtar kyun?
34. Grafana alerting aur Prometheus alerting — infra ke liye kaunsa aur kyun?
35. Grafana alert ka "Pending" state ka matlab?
36. Alert rule me "No Data" ko kaise handle karoge?
37. Silence aur mute timing me farak?
38. Dashboard bahut slow hai — char cheezein jo karoge?
39. Alert fire hua par email nahi aaya — debug order?

### Linux (section 22)

40. Load average kya measure karta hai, aur usko kis se compare karte ho?
41. Load high par CPU idle — kya chal raha hai?
42. `free -h` me kaunsa column dekhte ho aur kyun?
43. OOM kill confirm kaise karoge, Linux pe aur container me?
44. `df` full dikha raha hai par `du` kuch nahi dikha raha — kya hua?
45. Inode exhaustion kya hai aur kaise check karoge?
46. "Connection refused" aur "connection timeout" me farak kya batata hai?
47. Service chal rahi hai par connect nahi ho raha — pehla check?
48. `iostat -x 1` me kaunse do columns matter karte hain?
49. systemd me `Restart=on-failure` ke saath restart loop kaise rokte hain?
50. `Type=simple` aur `Type=notify` me farak?
51. Triage ke pehle 60 second me kaunse 6 commands chalaoge?

### Docker aur Kubernetes (section 23)

52. Exit code 137 ka matlab?
53. `CMD ["app"]` aur `CMD app` me farak — signals pe kya asar?
54. Dockerfile me layer order kaise chunte ho?
55. Pod `CrashLoopBackOff` me hai — tumhare pehle teen commands?
56. `kubectl logs --previous` kyun zaroori hai?
57. `Pending` pod ke teen possible causes?
58. Liveness me DB check daalne se kya ho jaata hai?
59. Requests aur limits me farak, aur limit cross hone pe CPU vs memory ka behaviour?
60. CPU throttling kaise pakdoge?
61. kube-state-metrics aur metrics-server me farak?
62. ConfigMap badla — pod ko naya value kab milega?

### Automation, DB, logs (sections 24-27)

63. Health check script me char cheezein jo honi chahiye?
64. `set -euo pipefail` kyun?
65. Bash me pipe ke andar `while` loop se array bahar khaali kyun aata hai?
66. Cron me script chal nahi rahi — teen common causes?
67. Slow query kaise pakdoge Postgres me, aur kis column se sort karoge?
68. `idle in transaction` khatarnak kyun hai?
69. App slow hai par DB idle hai — kya ho raha hai?
70. Elasticsearch cluster yellow aur red me farak?
71. ILM kya hai aur cost pe kya asar?
72. POST request retry karna khatarnak kyun, aur safe kaise banate ho?

### Scenario drill — ye out loud structure ke saath bolo (sections 17, 28)

- API slow hai, CPU aur memory normal — step by step kya karoge?
- Service down hai par alert nahi aaya — teen possible reasons?
- Ek service pe 5xx aa rahe hain par usme deploy nahi hua — kya poochoge?
- Dashboard sab green hai, users complain kar rahe hain — kahan dekhoge?
- Alerts bahut aa rahe hain, team ignore kar rahi hai — char kadam?
- Prometheus ka memory badh gaya — kya check karoge?
- p50 normal, p99 high — kya matlab?
- Memory leak ko OOM se pehle kaise pakdoge?
- Incident ke dauraan tumhara order kya hai — mitigate pehle ya diagnose pehle?
- RCA me "restarted the service" likhna kaafi kyun nahi hai?

### Apne project pe — ye sabse zyada poocha jayega

- Apne monitoring setup ka architecture whiteboard pe draw karke samjhao.
- Tumne kaunse custom metrics banaye aur **kyun** banaye?
- Watchdog kaise kaam karta hai, aur usme kaunse do guard rails hain?
- Dashboards code se kyun generate karte ho, UI me kyun nahi?
- `promql_check.py` kya karta hai aur uski zaroorat kyun padi?
- Tumhare do asli incidents — symptom, investigation, root cause, fix, aur
  monitoring me kya add kiya?
- Lab banate waqt tumse kya galti hui aur usse kya seekha?

> **Last cheez:** jo cheez tum nahi jaante, usko seedha bol dena. "Us pe mera
> hands-on nahi hai, par architecture ye hai aur mera X ka experience yahan
> transfer hota hai" — ye jawab bluff se hamesha behtar score karta hai, kyunki
> monitoring me galat confidence se outage lamba hota hai, aur interviewer ko
> ye pata hai.
