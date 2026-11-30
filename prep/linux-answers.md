# Linux Scenario Answers — kaise bolna hai

Har scenario me teen cheezein:

1. **Question** — jaise interviewer poochega
2. **Say this** — exactly kya bolna hai, simple English me, flow ke saath
3. **Cross-questions** — jo wo aage poochega, chhote jawab ke saath

Bolne ka pattern har jagah same rakho:

> **First** — kya check karunga. **Then** — uske baad kya. **If X, then Y** — branch logic.

Ye pattern isliye kaam karta hai ki interviewer ko dikhta hai tumhare paas ek
**method** hai, sirf commands ki list nahi. Aur branch wali line ("If load is
high but CPU is idle...") sabse zyada marks deti hai, kyunki wo batati hai ki
tum output **padh** sakte ho.

---

## 1. "Your production server is slow. How will you troubleshoot?"

### Say this

> "I'll start with basic server health checks. First, I'll run `uptime` and `nproc` to compare load average with CPU cores. Then I'll check available memory with `free -h`, disk utilisation with `df -h`, and the top resource consumers with `top -c`.
>
> I'll also check kernel logs with `dmesg -T` for OOM kills or I/O errors, and `systemctl --failed` for failed services.
>
> If load is high but CPU is idle, I'll investigate D-state processes and storage I/O rather than assuming a CPU shortage."

### Cross-questions

**Q: Why compare load with core count?**
**A:** "Load average is an absolute number, not a percentage. On a 4-core box, load 4 means fully busy and load 8 means work is queueing. Without the core count the number means nothing."

**Q: What exactly does load average measure?**
**A:** "Runnable processes plus processes in uninterruptible sleep. On Linux, I/O wait counts towards load. That's why you can see load 20 with an idle CPU."

**Q: Why `dmesg` and not application logs?**
**A:** "OOM kills and disk errors are kernel events. They never appear in application logs — the application just dies. `dmesg` is the only place you see them."

**Q: 1-minute load is 20, 15-minute is 5. What does that tell you?**
**A:** "The pressure is new and still building. If it were the other way round, the problem would be clearing on its own."

**Q: Everything looks normal but users still complain. Now what?**
**A:** "Then the problem isn't on this host. I'd check the application's own metrics, its downstream dependencies, and whether requests are even reaching this box — nginx logs or a black-box probe from outside."

---

## 2. "CPU is at 100%. How will you find what's causing it?"

### Say this

> "First I'll identify the process with `top -c` sorted by CPU, or `ps aux --sort=-%cpu | head`.
>
> Then I'll look at the CPU breakdown with `mpstat -P ALL 1`, because the mode matters. High `user` means application code. High `system` means syscalls, usually network or disk. High `iowait` means it isn't really CPU-bound. High `steal` means the hypervisor is taking our time slice.
>
> Once I have the process, I'll go one level deeper with `top -H -p <pid>` to find the thread, and then get a stack — `py-spy dump` for Python or `jstack` for Java — so I know which function is actually burning the CPU."

### Cross-questions

**Q: Why not just restart the process?**
**A:** "A restart buys time but loses the evidence. Once it's restarted I can't tell whether it was a hot loop, a bad query or genuine load — and it will come back."

**Q: What is `steal` time and what would you do about it?**
**A:** "It's CPU time the hypervisor gave to another VM. It means the host is oversubscribed, so it isn't our process at all. The fix sits with the infrastructure team or a different instance type."

**Q: `top` shows 400% but `nproc` is 4. Is that wrong?**
**A:** "No. In `top`, per-process CPU is per-core, so 400% means four full cores. The summary line at the top is the whole machine."

**Q: Why `py-spy` instead of `strace`?**
**A:** "`py-spy` reads the Python stack without stopping the process, so it's safe in production. `strace` traps every syscall and can slow the process badly — I keep that for last."

**Q: CPU is high on only one core out of eight. What does that mean?**
**A:** "Single-threaded work. The application isn't parallelising, so adding cores won't help — that's an application change, not a sizing problem."

---

## 3. "A process got killed on its own. How will you find out why?"

### Say this

> "First I'll confirm whether it was an OOM kill, because that's the most common cause. I'll run `dmesg -T | grep -i "killed process"` or `journalctl -k | grep -i oom`.
>
> In a container I'll check `docker inspect <c> --format '{{.State.OOMKilled}}'` and the exit code — 137 is 128 plus 9, meaning SIGKILL, which is almost always an OOM kill.
>
> Then I'll work out whether it was a leak or genuine load. I'll watch RSS over time with `ps -o pid,rss,etime`. If RSS climbs steadily and never comes back down, it's a leak. If it spiked with traffic, the limit is simply too low."

### Cross-questions

**Q: Why read `available` in `free -h` and not `free`?**
**A:** "Linux uses spare RAM for page cache, so `free` is almost always low on a healthy box. `available` is what the kernel can actually give an application, including reclaimable cache."

**Q: Difference between RSS and VSZ?**
**A:** "RSS is physical memory actually in use — that's what the OOM killer looks at. VSZ is virtual address space including mapped files and reservations, so it's normally much larger and not a concern."

**Q: Exit code 143 instead of 137 — what changed?**
**A:** "143 is 128 plus 15, so SIGTERM. That's a graceful stop — something asked it to shut down. It isn't an OOM kill."

**Q: Swap is being used. Is that a problem?**
**A:** "A little swap in use is fine. The problem is active swapping — in `vmstat 1`, if the `si` and `so` columns are continuously non-zero, the system is thrashing and performance will be terrible."

**Q: How would you have caught this before the kill?**
**A:** "Alert on the trend, not the level. `predict_linear` on RSS against the memory limit gives a few hours of warning, and restart count confirms it's recurring."

**Q: The OOM killer killed the wrong process. Why?**
**A:** "It picks by score, roughly proportional to memory used, so the biggest process dies — not necessarily the one that caused it. If a specific process must survive, you adjust its `oom_score_adj`."

---

## 4. "The disk is full. How will you fix it?"

### Say this

> "First I'll find which filesystem with `df -h`, and I'll also check `df -i` for inodes, because the disk can be out of inodes while space is still free.
>
> Then I'll drill down with `du -sh /* | sort -h`, and keep going into the biggest directory until I find the files.
>
> If `df` shows full but `du` doesn't account for it, that's a deleted file still held open by a process. I'll find it with `lsof +L1` and restart that process to release the space."

### Cross-questions

**Q: Why does deleting a file not free the space?**
**A:** "The kernel frees the blocks only when the last file handle closes. If a process still has it open, the directory entry is gone — so `du` can't see it — but the space is still allocated. `lsof +L1` lists files with a link count of zero."

**Q: What causes inode exhaustion?**
**A:** "Millions of small files — session files, cache entries, unrotated per-request logs. Space looks fine but you can't create a new file."

**Q: You found a 40 GB log file. Can you just delete it?**
**A:** "Not while it's open, or I hit exactly the problem we just discussed. I'd truncate it instead — `truncate -s 0 file` — which frees the space even with the handle open. Then fix log rotation."

**Q: How do you stop this recurring?**
**A:** "Log rotation with a size limit, `max-size` and `max-file` on the Docker logging driver, journal vacuuming, and an alert based on rate of change rather than a static percentage."

**Q: Why rate of change instead of a threshold?**
**A:** "A disk sitting at 86% for a year is noise. A disk at 60% and falling fast is a real problem that no static threshold catches. `predict_linear` tells me hours remaining, which is actionable."

---

## 5. "Load average is 20 but CPU is idle. What's happening?"

### Say this

> "That combination means processes are waiting, not computing. On Linux, load average includes processes in uninterruptible sleep, so I/O wait pushes it up.
>
> First I'll confirm with `iostat -xz 1`. I look at `await`, which is average wait in milliseconds — not `%util`, because on an SSD 100% utilisation is normal since it handles requests in parallel.
>
> Then I'll find who's doing the I/O with `iotop -o`, and list the blocked processes with `ps -eo state,pid,cmd | grep "^D"`.
>
> If it's an NFS or network mount, the processes will be stuck in D state on the mount, and the fix is on the storage side rather than the host."

### Cross-questions

**Q: Why is `await` more useful than `%util`?**
**A:** "`%util` only says the device was busy during the interval. A modern SSD can be 100% busy and still fast. `await` tells me how long requests actually waited, which is what the application feels."

**Q: What is D state exactly?**
**A:** "Uninterruptible sleep. The process is inside a kernel call waiting on I/O and cannot receive signals — so even `kill -9` won't work until the I/O completes or times out."

**Q: Can you kill a D-state process?**
**A:** "Not directly. Signals can't be delivered. You either wait for the I/O to finish or time out, or you fix the underlying storage. In the worst case the host needs a reboot."

**Q: How do you tell disk I/O from network I/O?**
**A:** "`iostat` only covers block devices. If the disks look fine but processes are still blocked, I check mounts — `mount | grep nfs` — and look at `/proc/<pid>/stack` to see which kernel function it's sitting in."

**Q: Load is 20 and you have 32 cores. Still a problem?**
**A:** "Not from a CPU point of view — there's headroom. But the I/O wait still means those processes are slow, so users still feel it. Load relative to cores tells you about CPU queueing, not about I/O."

---

## 6. "A service won't start. How will you debug it?"

### Say this

> "First `systemctl status myapp`. The exit code in that output usually tells me the cause straight away — 203 means the binary wasn't found or isn't executable, 217 means the user in the unit file doesn't exist, and 1 means the application itself exited with an error.
>
> Then `journalctl -xeu myapp` for the actual error, because `status` only shows the last few lines.
>
> I'll also run `systemctl cat myapp` to see the effective unit file including any drop-ins, since the file I'm reading may not be the one in use.
>
> And if I see 'start request repeated too quickly', that's the restart limit — I'll clear it with `systemctl reset-failed` before trying again."

### Cross-questions

**Q: You edited the unit file and restarted, but nothing changed. Why?**
**A:** "`systemctl daemon-reload` was missing. systemd caches unit files, so without a reload it keeps using the old definition."

**Q: Difference between `Type=simple` and `Type=notify`?**
**A:** "With `simple`, systemd considers the service ready as soon as the process starts — which is often a lie. With `notify`, the application signals readiness itself through `sd_notify`, so dependent units start at the right time."

**Q: How do you stop a restart loop from hammering the box?**
**A:** "`Restart=on-failure` with `RestartSec` for a delay, plus `StartLimitBurst` and `StartLimitIntervalSec` so systemd gives up after N attempts in a window instead of retrying forever."

**Q: How do you change a unit without editing the vendor file?**
**A:** "`systemctl edit myapp` creates a drop-in under `/etc/systemd/system/myapp.service.d/`. The original stays intact and survives package upgrades."

**Q: The service starts manually but not at boot.**
**A:** "It isn't enabled — `systemctl enable --now`. Or it is enabled but a dependency isn't ready at boot, in which case I'd check `After=` and `Wants=` in the unit."

---

## 7. "The application can't connect to a service on port 8000. How will you debug?"

### Say this

> "The error message tells me which direction to go, so I'll get that first.
>
> Connection refused means the packet arrived but nothing is listening — so it's the process, the port, or the bind address. Connection timed out means the packet never got a reply — so it's a firewall, a security group, or routing.
>
> For refused, I'll run `ss -tlnp` on the target and check both the port and the bind address. If it shows `127.0.0.1:8000`, it's only reachable from that host — `0.0.0.0:8000` is reachable from everywhere.
>
> For timeout, I'll test with `nc -zv host 8000`, then check `iptables -L -n` and the cloud security group."

### Cross-questions

**Q: It works with `curl localhost:8000` on the server but not from another machine.**
**A:** "Almost certainly a bind address. The service is listening on loopback only. The fix is in the application config, not the firewall."

**Q: Why use `127.0.0.1` instead of `localhost` in a health check?**
**A:** "`localhost` resolves to `::1` first on most systems. If the service listens only on IPv4, the check gets connection refused from a perfectly healthy server. I hit exactly this with an nginx health check."

**Q: What does 'no route to host' mean?**
**A:** "The kernel has no path to that network at all — a routing table or gateway problem, which I'd check with `ip r`."

**Q: You see thousands of TIME_WAIT connections. Is that a problem?**
**A:** "TIME_WAIT is normal after closing a connection. It becomes a problem when you exhaust the local port range on an outbound-heavy service. The real fix is connection pooling and keep-alive, not kernel tuning."

**Q: The app logs 'too many open files'. What's happening?**
**A:** "Usually sockets, not files — sockets are file descriptors too. Either the application isn't closing connections, or `LimitNOFILE` in the unit is too low. Note that a shell `ulimit` doesn't apply to a systemd service — it has to be set in the unit."

---

## 8. "DNS resolution seems broken. How will you check?"

### Say this

> "I'll check it two ways, because they test different paths.
>
> `dig +short hostname` asks the DNS server directly. `getent hosts hostname` goes through the system resolver, which follows `/etc/nsswitch.conf` — so it also sees `/etc/hosts`, mDNS and any other source.
>
> That distinction matters because the application resolves like `getent`, not like `dig`. So if `dig` works but the app can't resolve, I'd look at `/etc/hosts` for a stale entry, and at `/etc/resolv.conf` for the wrong resolver."

### Cross-questions

**Q: `dig` works but the application fails. What's the most likely cause?**
**A:** "A stale or wrong entry in `/etc/hosts`, which `dig` never reads. Second most likely is the resolver order in `nsswitch.conf`."

**Q: How do you check DNS inside a container?**
**A:** "The container has its own `/etc/resolv.conf`, usually pointing at Docker's embedded DNS on `127.0.0.11`. I'd `docker exec` in and run `getent hosts` from there — resolution works per namespace, so testing from the host proves nothing."

**Q: Resolution works but is slow.**
**A:** "Often an unreachable first nameserver — the resolver waits for a timeout before trying the second. I'd check `/etc/resolv.conf` and the `timeout` and `attempts` options. In Kubernetes, `ndots:5` causes extra lookups for external names."

**Q: How do you separate a DNS problem from a connectivity problem?**
**A:** "`curl -w` breaks the request into phases. If `time_namelookup` is high, it's DNS. If that's fast but `time_connect` is slow, it's the network or the server."

---

## 9. "Find out what's erroring in the logs."

### Say this

> "I'll start narrow and then look for patterns rather than reading lines.
>
> For a systemd service, `journalctl -u myapp --since "10 min ago" -p err` gives me errors in the recent window only.
>
> Then I'll group them, because ten thousand lines usually come down to three distinct problems: `grep -oE "(timeout|connection refused|deadlock)" app.log | sort | uniq -c | sort -rn`.
>
> If the logs are JSON, I use `jq` and filter on fields instead of regex — `jq -r 'select(.level=="ERROR") | .error_type'` — which is one reason I write structured logs."

### Cross-questions

**Q: Why group instead of reading the log?**
**A:** "Volume hides the signal. `sort | uniq -c | sort -rn` tells me in one line whether this is one problem repeating or several problems at once, and which is biggest."

**Q: How do you trace one request across several services?**
**A:** "A request id generated at the gateway and passed downstream in a header. Then one grep on that id gives the whole chain. In my setup the gateway sets `x-request-id` and every service logs it."

**Q: `tail -f` stops showing new lines. Why?**
**A:** "The file was rotated — `tail -f` is still following the old inode. `tail -F` follows the name and picks up the new file."

**Q: Logs are filling the disk. What do you do?**
**A:** "Short term, rotate and truncate. Longer term, fix the cause — usually a library logging at INFO per request. I had `httpx` logging every outbound call, about eighty lines a minute of pure noise, and setting that logger to WARNING fixed it."

**Q: What makes a log line useful?**
**A:** "Structured fields rather than a sentence, a request id, the error type, and enough context to act — service, route, duration. A line that says 'error occurred' costs storage and gives nothing."

---

## 10. "A process is hung and `kill -9` isn't working. What now?"

### Say this

> "First I'll check the process state with `ps -eo state,pid,wchan:25,cmd`.
>
> If the state is D, that's uninterruptible sleep — the process is inside a kernel call waiting on I/O and signals can't be delivered, which is why `kill -9` has no effect. The `wchan` column and `/proc/<pid>/stack` tell me which kernel function it's waiting in, and that usually points at a disk or an NFS mount.
>
> If the state is Z, it's a zombie — the process has already exited, it's just still in the process table because the parent never called `wait()`. You can't kill it; the fix is in the parent.
>
> For anything else I'd use `lsof -p <pid>` to see which file or socket it's sitting on, and `strace -p <pid>` to see what it keeps retrying."

### Cross-questions

**Q: So how do you actually clear a D-state process?**
**A:** "You wait for the I/O to complete or time out, or you fix the storage. If it's an NFS mount, remounting or recovering the server releases it. Sometimes a reboot is the only option — that's an honest answer, not a cop-out."

**Q: Are zombies dangerous?**
**A:** "A few are harmless — they hold only a process table entry, no memory. Thousands mean the parent has a reaping bug, and you can exhaust the PID limit. Restarting the parent lets init reap them."

**Q: Process is in S state and doing nothing. Is it hung?**
**A:** "S is interruptible sleep, which is the normal state for a process waiting for work. It's only a problem if it should be doing something — then I'd look at what it's waiting on with `lsof` and `strace`."

**Q: Can you tell whether it's deadlocked in the application?**
**A:** "Yes — a thread dump shows it. `py-spy dump` or `jstack` will show two threads each holding a lock the other wants. The process looks alive and uses no CPU."

---

## 11. "Nginx is returning 502. How will you debug it?"

### Say this

> "502 means nginx couldn't get a valid response from the backend, so the error log tells me which case it is.
>
> `tail -f /var/log/nginx/error.log`. 'connect() failed (111: Connection refused) while connecting to upstream' means the backend is down. 'upstream timed out' means the backend is alive but slow. 'no live upstreams' means all backends were marked down after `max_fails`.
>
> Then I'll test the backend directly, bypassing nginx, to confirm where the problem is.
>
> One thing I wouldn't do first is raise `proxy_read_timeout` — on a timeout that hides the symptom. The fix is in the backend."

### Cross-questions

**Q: How do you tell whether the time is going to nginx or the backend?**
**A:** "Log both `$request_time` and `$upstream_response_time`. `upstream_response_time` is the backend only. If upstream is 20 ms and request is 3 seconds, the backend is fine and the time is lost in the network, the client, or a very large response body."

**Q: Why `nginx -t` before reloading?**
**A:** "A reload with a bad config fails and, depending on how it's invoked, can leave you without a running nginx. `nginx -t` validates first. `nginx -T` dumps the full effective config, which is how I check what's actually loaded including includes."

**Q: Difference between reload and restart?**
**A:** "`reload` starts new workers with the new config and lets old workers finish their in-flight requests — no dropped connections. `restart` kills everything. In production I always reload."

**Q: What does `accepted` minus `handled` tell you?**
**A:** "Connections nginx accepted but dropped — it ran out of worker connections. Those requests never reached the application, so they're invisible in application metrics. It's a signal you only get from nginx."

**Q: 504 instead of 502 — what's different?**
**A:** "502 is a bad or refused response. 504 is a gateway timeout — the backend never answered in time. Both point at the backend, but 504 means it's slow rather than down."

---

## 12. "A container keeps restarting. How will you debug it?"

### Say this

> "First the exit code and the reason: `docker inspect <c> --format '{{.State.ExitCode}} {{.State.OOMKilled}} {{.RestartCount}}'`. 137 means SIGKILL, usually an OOM kill. 127 means command not found. 126 means not executable.
>
> Then the logs from the container that actually died — in Docker, `docker logs <c>` after a restart can show the new one, so I use `--since`. In Kubernetes it's `kubectl logs <pod> --previous`, which is the single most important flag here.
>
> If it's OOM, I'd compare `container_memory_working_set_bytes` against the limit. If it's a config error, the logs will show it in the first few lines."

### Cross-questions

**Q: In Kubernetes, CrashLoopBackOff — what are your first three commands?**
**A:** "`kubectl describe pod` for the Events section, `kubectl logs --previous` for the dead container's output, and `kubectl get events --sort-by=.lastTimestamp` for anything happening around it."

**Q: Why does `describe` matter more than logs sometimes?**
**A:** "Because some failures never produce logs. ImagePullBackOff, a missing ConfigMap, a failed liveness probe, an OOM kill — all of those show in Events, and the container may never have started to log anything."

**Q: The container exits with code 0 immediately. What's wrong?**
**A:** "The main process finished. Usually the command is a one-shot script or the shell form of CMD, so there's nothing to keep running. The container isn't crashing — it's completing."

**Q: Why does `CMD app` behave differently from `CMD [\"app\"]`?**
**A:** "Shell form runs the app under `/bin/sh`, so PID 1 is the shell and it doesn't forward SIGTERM. The app never gets a chance to shut down gracefully and gets SIGKILLed after the grace period. Exec form makes the app PID 1."

**Q: Liveness probe is restarting a healthy pod. Why?**
**A:** "Usually the probe checks a dependency, or its timeout is too aggressive for a loaded service. I hit this in my own lab — a slow endpoint blocked the event loop, the health endpoint timed out, and the watchdog restarted a service that was only slow. Liveness should be cheap and dependency-free; dependency checks belong in readiness."

---

## 13. "A script runs manually but not from cron. Why?"

### Say this

> "Four causes, and I'd check them in this order.
>
> First, PATH. Cron gives you a minimal PATH, so any command found by the shell interactively may not be found by cron. I use absolute paths in the script.
>
> Second, environment variables. Cron doesn't load `.bashrc` or `.profile`, so anything the script expects from the environment won't be there.
>
> Third, the `%` character is special in a crontab and has to be escaped — that bites anyone using `date +%Y-%m-%d`.
>
> Fourth, output goes nowhere, so the error is invisible. I always append `>> /var/log/myjob.log 2>&1`.
>
> To reproduce it I run the script with an empty environment: `env -i /bin/sh -c '/opt/scripts/myjob.sh'`. That's the closest thing to how cron runs it."

### Cross-questions

**Q: How do you confirm cron even tried to run it?**
**A:** "`grep -i cron /var/log/syslog` on Debian or Ubuntu, or `journalctl -u cron`. That tells me whether cron fired the job at all, which separates a scheduling problem from a script problem."

**Q: Two instances of the job overlapped. How do you prevent that?**
**A:** "`flock -n /var/lock/myjob.lock` in front of the command. The `-n` makes it exit immediately rather than queue, so a slow run doesn't stack up behind itself."

**Q: Cron or systemd timer — which would you pick?**
**A:** "Timers for anything new. You get real logs through journald, dependency ordering, `Persistent=true` so a missed run catches up after a reboot, and randomised delays. Cron is fine for simple jobs and is everywhere."

**Q: The job runs but produces nothing. Where do you look?**
**A:** "The redirect log first. If that's empty too, the script probably exited early — so I check its exit code and add `set -euo pipefail`, because without that a failed command just carries on and the script looks like it worked."

---

## 14. "Permission denied, but the permissions look correct."

### Say this

> "First `namei -l` on the full path, not `ls -l` on the file. That prints the permissions of every directory along the way, and the usual cause is a parent directory missing the execute bit — you can't traverse into it, no matter what the file itself allows.
>
> Then I'd test as the actual user with `sudo -u appuser -- /path/to/thing`, because my own permissions prove nothing.
>
> If everything looks right and it's still denied, on RHEL or CentOS I'd check SELinux — `getenforce`, then `ausearch -m avc -ts recent` for the exact denial."

### Cross-questions

**Q: Why does a directory need the execute bit?**
**A:** "On a directory, execute means 'traverse'. Read lets you list the names; execute lets you reach what's inside. Without it you can't open a file in there even with full permissions on the file."

**Q: SELinux is blocking it. Would you disable SELinux?**
**A:** "No. `setenforce 0` makes the symptom go away and leaves the box less secure. The right fix is the correct context — `restorecon` for a file in the wrong place, or `semanage fcontext` to add a rule for a non-standard path."

**Q: What's the difference between 755 and 644?**
**A:** "755 is read-write-execute for the owner and read-execute for everyone else — directories and executables. 644 is read-write for the owner and read-only for others — normal files. A script needs the execute bit, so 644 gives 'permission denied' even though you can read it."

**Q: `chmod 777` fixes it. Is that acceptable?**
**A:** "It proves it's a permissions issue, so it's useful as a diagnostic, but it isn't a fix — it lets anyone on the box write there. I'd find the minimum that works, which is usually group ownership plus group write."

---

## 15. "You're on-call, an alert fires at 2am. Walk me through what you do."

### Say this

> "First I acknowledge it, so nobody else duplicates the work and the clock starts.
>
> Then I assess impact before I touch anything — how many users, which feature, is there data loss risk. That decides severity, not how alarming the alert sounds.
>
> Then I stabilise. Rollback, scale out, turn off a feature flag, shift traffic — whatever stops the bleeding. Mitigation comes before diagnosis, because users shouldn't wait for me to understand it.
>
> Then I communicate — a short update at a fixed interval, in business terms.
>
> Only then do I diagnose properly: metrics, logs, traces, and recent changes. And afterwards I write the RCA with corrective and preventive actions, plus whatever monitoring gap let it get this far."

### Cross-questions

**Q: You restarted the service and it recovered. Is the incident closed?**
**A:** "The outage is over; the incident isn't. A restart is a mitigation, not a fix. If the RCA says 'restarted the service', there is no RCA — it will happen again."

**Q: How do you decide severity?**
**A:** "Impact times scope. Complete outage or data loss is the top severity. A major feature down for a large subset is next. Degraded with a workaround is lower. I'd rather state the impact in numbers than argue about a label."

**Q: What goes in an RCA?**
**A:** "Summary, impact in numbers, a timeline in UTC built from monitoring data rather than memory, the actual root cause, how it was detected, corrective and preventive actions with an owner — and the monitoring gap. If a user told us before an alert did, that gap is itself an action item."

**Q: The same incident has happened three times. What does that tell you?**
**A:** "The preventive action never got done. I'd raise the permanent fix with a priority and, until it lands, at least improve detection so we aren't finding out from users."

**Q: What's a blameless postmortem and why does it matter?**
**A:** "If people expect blame, they leave details out, and then you never find the real cause. The question isn't who made the mistake — it's what in the system allowed the mistake to reach production."

---

## Bolne ke liye paanch rule

1. **Flow bolo, list nahi.** "First... then... if X then Y" — har jawab me ye structure rakho.
2. **Branch wali line sabse zyada marks deti hai.** "If load is high but CPU is idle, I'll look at I/O" — ye batati hai tum output padh sakte ho.
3. **Ek galat jawab bhi bolo jo tum nahi karoge.** "I wouldn't raise the timeout first, because that hides the symptom." Isse judgement dikhta hai.
4. **Jo nahi pata, seedha bol do.** "I haven't done that in production, but the approach would be..." — bluff pakda jaata hai, honesty score karti hai.
5. **Jawab 45–60 second me khatam karo.** Lamba jawab me interviewer rok dega. Chhota jawab doge to wo khud aage poochega — aur wahi tum chahte ho.
