# Standard Statements — jo bolna hi bolna hai

Ye lines kisi ek sawaal ki nahi hain. Inko **kahin bhi** ghusa sakte ho, aur
har ek se interviewer ko ek signal milta hai jo command-list se nahi milta.

Rule: ek jawab me **ek** aisi line kaafi hai. Teen daal do to ratt ke aaye
lagoge.

---

## 1. Kisi bhi technical answer ki shuruaat

> **"I'll start with the basic checks, then narrow down."**

> **"Let me separate two cases, because the fix is different for each."**

> **"Before I change anything, I'd confirm the impact — how many users and which feature."**

> **"First I'd confirm it's still happening, so I'm not debugging a ghost."**

Aur **har** technical answer ka structure ye rakho:

> **"First ... Then ... And if X, then I'd look at Y instead of Z."**

Wo aakhri branch wali line sabse zyada marks deti hai. Wo batati hai ki tum
output **padh** sakte ho, sirf command yaad nahi kiya.

---

## 2. Signature lines — jo seniority dikhati hain

Inme se 5–6 yaad kar lo. Har round me kaam aayengi.

**Incident response pe:**

> **"A restart buys time but loses the evidence."**

> **"Mitigation comes before diagnosis. Users shouldn't wait for me to understand it."**

> **"A restart is a mitigation, not a fix. If the RCA says 'restarted the service', there is no RCA."**

> **"If a service breaks and it didn't change, I ask who else talks to its datastore."**

**Monitoring design pe:**

> **"A green scrape target is not coverage. An empty panel looks exactly like a quiet system."**

> **"I alert on absence, not just on errors. A scheduler that stops produces no errors at all."**

> **"Errors as a ratio, not a count. Fifty errors means nothing until you know out of how many."**

> **"I'd rather alert on rate of change than on a level. A disk at 86% for a year is noise; a disk at 60% and falling fast is a real problem."**

> **"The window is part of the query's meaning — a short one during an incident, a long one for a trend."**

**Alerting pe:**

> **"If an alert isn't actionable, it isn't an alert — it's a dashboard panel."**

> **"Alert fatigue is more dangerous than a single outage, because then the real alert gets ignored too."**

> **"I alert on symptoms, not on causes. One alert per cause means fifteen pages for one outage."**

**Probes aur reliability pe:**

> **"Liveness should be cheap and dependency-free. Dependency checks belong in readiness."**

> **"Readiness failing means take me out of the load balancer, not kill me."**

**Automation pe:**

> **"Dashboards as code, because hand-written JSON drifts within a week and nobody reviews a four-thousand-line diff."**

> **"Any restart automation needs a failure threshold and a cooldown, or the watchdog becomes the outage."**

---

## 3. Jo tum NAHI karoge — ye judgement dikhata hai

Pattern bahut strong hai: ek galat fix bolo, aur kyun galat hai.

> **"I wouldn't raise the timeout first — that hides the symptom and changes nothing."**

> **"I wouldn't disable SELinux. That makes the symptom go away and leaves the box less secure."**

> **"I wouldn't tune the threshold. I'd move the alert from a count to a ratio, because the count moves with traffic."**

> **"I wouldn't delete that log file while it's open — I'd truncate it, or I hit the same disk problem again."**

> **"I wouldn't put a database check in a liveness probe. If the database slows down, every pod restarts and the outage gets longer."**

> **"chmod 777 proves it's a permissions problem, but it isn't a fix."**

---

## 4. Jab kuch nahi pata

Bluff pakda jaata hai. Ye teen lines bachati hain, aur actually score karti hain.

> **"I haven't done that in production, but the approach would be ..."**

> **"I know the architecture, not the operational edge cases. I'd want to shadow someone on-call before owning it."**

> **"I'd rather say I don't know than guess. In monitoring, wrong confidence makes outages longer."**

Aur agar tool ka naam hi nahi suna:

> **"That one I haven't used. Is it filling the same role as X? Then my experience with X would transfer."**

---

## 5. Apna kaam laane ki lines — shabd yaad kar lo

**Payload incident:**

> **"A screen was slow and CPU, database and error rate all looked normal. The API was returning the entire order history in one 40 to 50 MB response. Response size was the only metric that caught it, and the fix was pagination."**

**Shared database incident:**

> **"The orders API started failing with lock timeouts in bursts, with no deployment. The cause was a second backend sharing the same database, holding row locks on orders while it ran a reporting job. Two codebases, one database, and no shared on-call view."**

**Apni galti (behavioural round):**

> **"In my own lab I called a synchronous Redis client from inside an async middleware, on every request. Latency went from 180 milliseconds to three seconds and health probes started timing out. I measured it, moved the call off the request path, and wrote it up. The average came back to 137 milliseconds."**

**Monitoring ne outage badtar kiya — ye line yaad rakho:**

> **"A slow endpoint blocked the event loop, so the health check timed out, and the watchdog restarted a service that was only slow. The monitoring made the outage worse and destroyed the evidence."**

**Project line:**

> **"I built an observability lab — twelve Python services, Prometheus with forty targets, six Grafana dashboards generated from code, and twelve injectable failure scenarios. There's also a test that asserts every dashboard query actually returns data."**

---

## 6. Beech me use karne wali transitions

> **"The reason I check that first is ..."** — kaaran dena, sirf step nahi

> **"That tells me it's X and not Y."** — elimination dikhana

> **"At that point I'd stop and ask ..."** — jab information chahiye

> **"That's the mitigation. The fix is different."** — do cheezein alag karna

> **"I'd want to confirm that with data rather than assume it."**

---

## 7. Answer khatam karne ki lines

> **"Is that the level of detail you wanted, or should I go deeper on any part?"**

> **"Do you want me to walk through how I'd alert on that?"**

Ye do lines interviewer ko control deti hain, aur tumhe pata chal jaata hai ki
wo kya sunna chahta hai.

---

## 8. HR aur behavioural ke standard jawab

**"Tell me about yourself"** — char beat: kitna experience, abhi kya karte ho,
ek asli incident, kyun ye role. 50 second me khatam.

**"Why are you leaving?"**

> **"My work has shifted from development towards operations and monitoring, and that's the side I find more interesting. This role is that full time, at a bigger scale."**

**"Why this role?"**

> **"It puts four things I enjoy in one place — monitoring platforms, Linux troubleshooting, automation, and the AI side of observability."**

**"Your weakness?"**

> **"I don't have production hands-on with VictoriaMetrics or OpenSearch. I understand the architecture, and VictoriaMetrics is Prometheus-compatible so my PromQL transfers, but I'd be learning the operational side. I say what I don't know, because wrong confidence in monitoring is expensive."**

**"Full stack se monitoring kyun?"** — isko strength banao:

> **"I can write the application, run it on Linux, monitor it, and go down to the code when something breaks. In an L2 role that combination is why I'm useful, not a limitation."**

**"Where do you see yourself?"**

> **"Owning the observability platform rather than just using it — alerting quality, automation, and reducing how much of this needs a human at 2am."**

**"Pressure me kaam kiya hai?"**

> **"Yes — and the thing I learned is to stabilise first and diagnose second. The instinct is to understand it before touching it, but users are waiting."**

---

## 9. Jo sawaal TUM poochoge

Ek bhi na poochna sabse bura signal hai. Do ya teen ready rakho.

> **"What's the current scale — how many services, roughly how many series, and which TSDB?"**

> **"How does the on-call rotation work, and roughly how many alerts per shift?"**

Ye doosra question senior lagta hai, kyunki **alert volume** hi actual job
quality batata hai.

> **"Are dashboards and alert rules in version control, or managed in the UI?"**

> **"Where is the AI-driven analytics part — exploration, a POC, or something running in production?"**

> **"What would success look like in the first ninety days?"**

---

## 10. Paanch rule — bolne ka

1. **Flow bolo, list nahi.** "First ... then ... if X then Y."
2. **Ek branch line daalo** har technical answer me.
3. **Ek galat fix bolo** aur kyun galat hai.
4. **Jo nahi pata seedha bol do**, phir approach batao.
5. **45–60 second me khatam karo.** Chhota jawab doge to wo aage poochega, aur wahi tum chahte ho.

---

## Ek page ka nichod — agar kuch aur yaad na rahe

| Kab | Kya bolo |
|---|---|
| Technical answer shuru | "I'll start with the basic checks, then narrow down." |
| Beech me, hamesha | "And if X, then I'd look at Y instead of Z." |
| Incident pe | "Mitigation comes before diagnosis." |
| Restart pe | "A restart buys time but loses the evidence." |
| Monitoring design pe | "A green scrape target is not coverage." |
| Alerting pe | "Errors as a ratio, not a count." |
| Scheduler pe | "I alert on absence, not just on errors." |
| Probes pe | "Liveness cheap and dependency-free; dependency checks in readiness." |
| Galat fix reject karne | "That hides the symptom and changes nothing." |
| Nahi pata | "I haven't done that in production, but the approach would be ..." |
| Answer khatam | "Is that the level of detail you wanted?" |
