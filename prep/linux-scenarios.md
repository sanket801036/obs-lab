# Linux Scenario Commands (Hinglish)

Interviewer definition nahi poochega, scenario dega. Har scenario me: **commands
order me**, phir **output me kya dekhna hai**, phir **wo kya batata hai**.

Sabse important baat: command ka naam bolna kaafi nahi. "`top` chalaunga" se
koi impress nahi hota. "`top -c` chalaunga aur `%CPU`, `RES` aur `S` column
dekhunga, `S` me `D` dikha to process disk pe block hai" — isse hota hai.

---

## 1. "Server slow hai" — pehle 60 second

```bash
uptime                      # load average: 1min, 5min, 15min
nproc                       # kitne cores hain - load isse compare karo
free -h                     # memory: available column dekho
df -h                       # disk full?
top -c                      # kaun kha raha hai (-c = pura command dikhao)
dmesg -T | tail -30         # OOM kill? disk error? (-T = padhne layak time)
systemctl --failed          # koi service down?
```

**Output me kya dekho:**

| Dikha | Matlab | Aage kahan jao |
|---|---|---|
| Load > cores, CPU bhi high | Genuinely CPU-bound | Scenario 2 |
| Load > cores, **CPU idle** | I/O pe block | Scenario 5 |
| `available` memory bahut kam | Memory pressure, swapping | Scenario 3 |
| `df` me 100% | Disk full | Scenario 4 |
| `dmesg` me "Killed process" | OOM kill hua | Scenario 3 |
| Load normal, sab normal | Problem host pe nahi hai — app ya downstream | Scenario 6, 9 |

> **Interview line:** "Main pehle ye chhe cheez dekhta hoon — load, cores,
> memory, disk, top processes aur kernel ring buffer. Isse 80% cases me
> direction mil jaati hai. `dmesg` isliye zaroori hai ki OOM kill aur disk
> error **sirf wahan** dikhte hain, application logs me nahi."

**Load average ko samjho:** ye runnable **plus uninterruptible (D state)**
tasks ka average hai. Linux pe I/O wait bhi load me count hota hai — isliye
"load 20 par CPU idle" ka matlab disk ya network pe block hona hai, CPU
shortage nahi. 1min > 15min = pressure naya hai; ulta = clear ho raha hai.

---

## 2. "CPU 100% hai, kaun kha raha hai"

```bash
top -c                                  # P dabao = CPU se sort
ps aux --sort=-%cpu | head -10          # snapshot, scriptable
mpstat -P ALL 1 3                       # per-core breakdown
pidstat -u 1 5                          # per-process, samay ke saath
top -H -p <pid>                         # us process ki THREADS
```

**CPU modes ka matlab — ye poocha jaata hai:**

| Mode | Matlab | Kya dekho |
|---|---|---|
| `us` (user) | Application code | Normal busy — code ya load |
| `sy` (system) | Kernel/syscalls | Bahut high = network/disk syscall storm, ya context switching |
| `wa` (iowait) | Storage ka intezaar | Disk bottleneck — scenario 5 |
| `si`/`hi` | Software/hardware interrupts | Network card flood, driver issue |
| `st` (steal) | Hypervisor ne time le liya | **Noisy neighbour** — VM pe tumhari galti nahi |

**Thread level pe jao:**

```bash
top -H -p 12345                          # kaunsi thread
py-spy dump --pid 12345                  # Python: kya chal raha hai abhi
jstack 12345 | head -60                  # Java
strace -p 12345 -c -f                    # syscall summary (overhead hai, dhyan se)
perf top -p 12345                        # kaunsa function
```

> **Bolo:** "`top -H` se thread milti hai, par thread id se kuch pata nahi
> chalta. Python me `py-spy dump` se actual stack dikh jaata hai bina process
> restart kiye — production me ye bahut useful hai. `strace` last resort hai
> kyunki wo process ko slow kar deta hai."

---

## 3. "Memory full hai / process mar gaya"

```bash
free -h                                      # available dekho, free nahi
ps aux --sort=-%mem | head -10               # top memory consumers
dmesg -T | grep -iE "oom|killed process"     # OOM kill confirm
journalctl -k --since "1 hour ago" | grep -i oom
cat /proc/meminfo | grep -iE "memavail|swap|dirty"
vmstat 1 5                                   # si/so = swap in/out
smem -rs rss -c "pid name rss pss"           # PSS = shared memory ka honest hisaab
```

**`free -h` kaise padhte hain:**

```
              total   used   free   shared  buff/cache   available
Mem:           7.7G   2.1G   180M     120M        5.4G        5.2G
                                ^^^^                          ^^^^
                           ye IGNORE karo              ye DEKHO
```

> **Sabse common galti:** `free` column dekh ke panic karna. Linux spare RAM
> ko page cache banata hai — `free` kam hona **healthy** hai. `available` wo
> hai jo application ko mil sakta hai. Interview me ye bolna strong signal hai.

**OOM kill confirm:**

```bash
# host pe
dmesg -T | grep -i "killed process"
# container me
docker inspect <c> --format '{{.State.OOMKilled}} exit={{.State.ExitCode}}'
# exit code 137 = 128 + 9 (SIGKILL) = usually OOM
```

**Leak hai ya normal usage?**

```bash
# RSS baar-baar dekho - steady upward slope jo kabhi na gire = leak
watch -n 30 'ps -o pid,rss,etime,cmd -p <pid>'
```

| Term | Matlab |
|---|---|
| **RSS** | Actual physical RAM — yahi matter karta hai |
| **VSZ** | Virtual address space — bada hona normal hai, ignore karo |
| **PSS** | Shared pages ka fair share — multi-process app me sahi number |
| **Swap si/so** | `vmstat` me continuously non-zero = active swapping = performance tabah |

---

## 4. "Disk full hai" — aur wo classic trap

```bash
df -h                                        # kaunsa filesystem
df -i                                        # INODES - ye bhi full ho sakte hain
du -sh /* 2>/dev/null | sort -h              # top-down drill, root se
du -sh /var/* 2>/dev/null | sort -h          # phir andar jao
du -ah /var/log | sort -h | tail -20         # sabse badi files
find / -xdev -type f -size +500M 2>/dev/null -exec ls -lh {} \;
lsof +L1                                     # DELETED files jo khuli hain
```

**Teen alag problems, teen alag fix:**

| Symptom | Problem | Fix |
|---|---|---|
| `df -h` 100%, `du` bhi bada dikha raha hai | Normal disk full | Files delete/rotate karo |
| `df -h` 100%, par `du` kuch nahi dikha raha | **File delete ho gayi, process ne handle khula rakha hai** | `lsof +L1` se dhoondho, process restart karo |
| `df -h` me space hai, par "No space left on device" | **Inodes full** — `df -i` 100% | Lakhon chhoti files delete karo (session/cache files) |

> **Ye sabse zyada poocha jaane wala Linux trap hai.** Jawab: "`df` filesystem
> se poochta hai, `du` directory tree walk karta hai. Agar kisi process ne file
> ka handle khula rakha hai aur file delete ho gayi, to kernel space release
> nahi karta jab tak handle band na ho. `du` ko wo file dikhti nahi kyunki
> directory me entry nahi hai. `lsof +L1` wahi files dikhata hai jinka link
> count 0 hai. Fix: us process ko restart karo (ya log rotate me `copytruncate`
> use karo)."

**Log rotation:**

```bash
ls -lh /etc/logrotate.d/                     # kaunse configs hain
logrotate -d /etc/logrotate.d/nginx          # dry run, kuch change nahi karega
logrotate -f /etc/logrotate.d/nginx          # force rotate abhi
journalctl --disk-usage                      # systemd journal kitna le raha
journalctl --vacuum-size=500M                # journal trim karo
docker system df                             # Docker kahan kha raha hai
```

---

## 5. "Load high hai par CPU idle hai" — I/O bottleneck

```bash
iostat -xz 1 5                 # x = extended, z = idle devices chhodo
iotop -o                       # o = sirf jo actually I/O kar rahe hain
pidstat -d 1 5                 # per-process disk I/O
vmstat 1 5                     # b column = blocked processes
ps -eo state,pid,cmd | grep "^D"   # D state = uninterruptible sleep
cat /proc/<pid>/stack          # kernel me kahan atka hai
```

**`iostat -xz 1` me do columns:**

| Column | Matlab |
|---|---|
| `%util` | Device kitna busy hai. SSD pe 100% bhi theek ho sakta hai (parallel queues) |
| `await` | **Average wait in ms — yahi asli signal hai.** NVMe pe 1-2ms normal, 50ms+ problem |
| `aqu-sz` | Average queue depth. Bada = requests line me khade hain |
| `r/s`, `w/s` | Read/write operations per second |

> **Interview line:** "`%util` 100% dekh ke panic nahi karte. Modern SSD
> parallel requests handle karta hai, to 100% busy matlab saturated nahi hota.
> Asli signal `await` hai — agar wo normal hai to device theek hai, bas kaam
> zyada hai. `await` high = device genuinely slow ya overloaded."

**`D` state kya hai:** uninterruptible sleep — process kernel me I/O ka
intezaar kar raha hai aur usko signal bhi nahi bheja ja sakta. `kill -9` bhi
kaam nahi karega. Yahi load average me count hota hai aur "load high, CPU
idle" banata hai. NFS hang pe ye bahut dikhta hai.

---

## 6. "Service down hai / start nahi ho rahi"

```bash
systemctl status myapp                        # state, pid, last 10 log lines
systemctl is-active myapp; systemctl is-enabled myapp
journalctl -u myapp -n 100 --no-pager         # recent logs
journalctl -u myapp --since "10 min ago" -p err
journalctl -xeu myapp                         # x = extra explanation
systemctl cat myapp                           # effective unit file + drop-ins
systemd-analyze verify myapp.service          # unit file me syntax error?
```

**`systemctl status` me kya dekho:**

```
● myapp.service - My App
     Loaded: loaded (/etc/systemd/system/myapp.service; enabled)
     Active: failed (Result: exit-code) since Sun 2026-11-30 10:14:02 IST
    Process: 2841 ExecStart=/usr/bin/python3 /opt/myapp/run.py (code=exited, status=1/FAILURE)
                                                                           ^^^^^^^^^^
                                                              yahi asli clue hai
```

| Dikha | Matlab |
|---|---|
| `status=1/FAILURE` | App ne khud error pe exit kiya — logs me actual error hoga |
| `status=203/EXEC` | **Binary/script nahi mila ya executable nahi hai** — path galat ya `chmod +x` nahi |
| `status=217/USER` | Unit me jo `User=` likha hai wo exist nahi karta |
| `status=127` | Command not found (shell ke andar se) |
| `signal=SIGKILL` / `status=137` | OOM kill ya `kill -9` |
| `Result: timeout` | `TimeoutStartSec` cross ho gaya — app ready hone me der lagi |
| "start request repeated too quickly" | **Restart loop** — `StartLimitBurst` hit ho gaya |

**Restart loop toda kaise:**

```bash
systemctl reset-failed myapp     # counter reset, phir start karne do
# aur unit me:
#   Restart=on-failure
#   RestartSec=5
#   StartLimitIntervalSec=300
#   StartLimitBurst=5
```

**Unit file edit karna (overwrite ke bina):**

```bash
systemctl edit myapp             # drop-in banata hai, original chhodta hai
systemctl daemon-reload          # unit file badalne ke BAAD ye zaroori hai
systemctl restart myapp
```

> **`daemon-reload` bhoolna** sabse common galti hai. Unit file edit kiya aur
> restart kiya par purani config chal rahi hai — kyunki systemd ne naya file
> padha hi nahi.

---

## 7. "Connect nahi ho raha" — port aur network

```bash
ss -tlnp                              # kaun sun raha hai (t=tcp l=listen n=numeric p=process)
ss -tnp state established | head      # active connections
curl -sv -m 5 http://host:8000/health # -v se poora handshake dikhta hai
nc -zv host 8000                      # sirf TCP connect test
timeout 3 bash -c "</dev/tcp/host/8000" && echo open || echo closed
ip a; ip r                            # IP aur routing
sudo iptables -L -n -v | head -30     # firewall rules
getenforce                            # SELinux enforcing hai? (RHEL)
```

**Do error, do bilkul alag cause — ye zaroor poocha jaata hai:**

| Error | Matlab | Kahan dekho |
|---|---|---|
| **Connection refused** | Packet pahuncha, par kuch sun nahi raha (RST wapas aaya) | Process down hai, ya galat port, ya galat **bind address** |
| **Connection timed out** | Packet gaya hi nahi / jawab nahi aaya | Firewall DROP, security group, galat route, ya host hi down |
| **No route to host** | Routing table me raasta nahi | `ip r`, gateway |
| **Name or service not known** | DNS fail | Scenario 8 |

**Bind address ka trap:**

```bash
ss -tlnp | grep 8000
# LISTEN 0 128 127.0.0.1:8000   <- SIRF localhost se reachable
# LISTEN 0 128       0.0.0.0:8000   <- sab se reachable
# LISTEN 0 128          [::]:8000   <- IPv6 (aur dual-stack usually)
```

> **Classic case:** service chal rahi hai, `curl localhost:8000` host pe kaam
> karta hai, par doosre machine se nahi. Cause: app `127.0.0.1` pe bind hai.
> Fix app config me hai, firewall me nahi.

**IPv4/IPv6 ka trap:** `localhost` pehle `::1` (IPv6) try karta hai. Agar app
sirf IPv4 pe sun raha hai to "connection refused" aayega — ek healthy server
se. Isliye healthcheck me `127.0.0.1` likho, `localhost` nahi.

**Socket exhaustion:**

```bash
ss -s                                     # summary: total, TCP states ka count
ss -tan state time-wait | wc -l           # TIME_WAIT kitne
cat /proc/sys/net/ipv4/ip_local_port_range
ulimit -n                                 # open files limit (sockets bhi files hain)
cat /proc/<pid>/limits | grep -i "open files"
ls /proc/<pid>/fd | wc -l                 # is process ne kitne khole hain
```

> "Too many open files" ka matlab file nahi, usually **socket** hai. App
> connections band nahi kar raha (connection pool missing), ya `ulimit -n`
> default 1024 pe hai. systemd me `LimitNOFILE=65535` set karte hain — aur
> dhyan rakho ki shell ka `ulimit` systemd service pe apply nahi hota.

---

## 8. "DNS ka issue lag raha hai"

```bash
getent hosts api.example.com      # ye /etc/nsswitch.conf follow karta hai - app jaisa
dig +short api.example.com        # ye SEEDHA DNS se poochta hai
dig api.example.com +trace        # poori resolution chain
cat /etc/resolv.conf              # kaunsa resolver
cat /etc/hosts                    # koi local override?
systemd-resolve --status          # systemd-resolved wale systems pe
resolvectl query api.example.com
```

> **`getent` vs `dig` — ye farak bolna chahiye:** `dig` seedha DNS server se
> baat karta hai. `getent hosts` glibc ka resolver use karta hai, jo
> `/etc/nsswitch.conf` follow karta hai — matlab `/etc/hosts`, mDNS, LDAP sab.
> **Application `getent` ki tarah resolve karta hai, `dig` ki tarah nahi.**
> Isliye "`dig` kaam kar raha hai par app ko host nahi mil raha" ka answer
> usually `/etc/hosts` me stale entry ya `nsswitch` ka order hai.

**Latency aur packet loss:**

```bash
ping -c 20 host                   # loss % aur rtt min/avg/max
mtr -r -c 20 host                 # hop-by-hop, kahan loss ho raha hai
traceroute -T -p 443 host         # TCP traceroute (ICMP block ho to)
curl -w "dns=%{time_namelookup} connect=%{time_connect} tls=%{time_appconnect} ttfb=%{time_starttransfer} total=%{time_total}\n" -o /dev/null -s https://host/
```

> Wo `curl -w` wala command yaad rakho — ek line me batata hai ki time **kahan**
> gaya: DNS me, TCP connect me, TLS handshake me, ya server ke sochne me
> (`ttfb`). "API slow hai" ko iss ek command se chaar possible causes me baant
> sakte ho.

---

## 9. "Logs me error dhoondho"

```bash
journalctl -u myapp -f                             # follow
journalctl -u myapp --since "10 min ago" -p err    # priority: err aur upar
journalctl -u myapp --since "2026-11-30 10:00" --until "10:30"
journalctl -k --since today | grep -i -E "oom|error|fail"
journalctl -u myapp -o cat | tail -50              # bina metadata, raw lines

# plain files
tail -f /var/log/nginx/error.log
grep -c "500" /var/log/nginx/access.log            # kitne 500 aaye
grep -iE "timeout|refused|deadlock" app.log | tail -20
```

**Pattern nikalna — raw grep se zyada useful:**

```bash
# top error messages, grouped
grep -oiE "(timeout|connection refused|deadlock|oom|500|502)" app.log \
  | sort | uniq -c | sort -rn

# JSON logs - jq se field-wise
tail -2000 app.log | jq -r 'select(.level=="ERROR") | "\(.service) \(.error_type)"' \
  | sort | uniq -c | sort -rn

# nginx: slow requests (last field = request_time)
awk '$NF > 1.0 {print $NF, $7}' /var/log/nginx/access.log | sort -rn | head -20

# nginx: status code distribution
awk '{print $9}' /var/log/nginx/access.log | sort | uniq -c | sort -rn

# ek request id se poori chain (multi-service)
grep "req-abc123" /var/log/*/app.log
```

> **Bolo:** "Main raw lines padhne ki jagah pattern banata hoon — `sort | uniq
> -c | sort -rn` se pata chalta hai ki 10,000 lines me actually 3 hi distinct
> problems hain. Aur structured JSON logs isliye likhta hoon ki `jq` se
> field-wise filter kar sakun, regex se nahi."

---

## 10. "Process hang ho gaya hai"

```bash
ps -eo state,pid,ppid,etime,wchan:25,cmd | grep -v "^S"
cat /proc/<pid>/status | grep -iE "state|threads"
cat /proc/<pid>/wchan; echo        # kernel function jisme atka hai
cat /proc/<pid>/stack              # kernel stack (root chahiye)
ls -l /proc/<pid>/fd | tail -20    # kaunsi file/socket khuli hai
strace -p <pid> -f -tt             # live syscalls - kya try kar raha hai
lsof -p <pid> | grep -i tcp        # kis connection pe baitha hai
```

**Process states:**

| State | Matlab | Kya karna |
|---|---|---|
| `R` | Running/runnable | Normal busy |
| `S` | Interruptible sleep | Normal — kaam ka intezaar |
| `D` | **Uninterruptible sleep** | I/O pe atka. `kill -9` bhi nahi chalega. Storage/NFS dekho |
| `Z` | Zombie | Mar gaya par parent ne reap nahi kiya. **Parent ka bug hai** |
| `T` | Stopped | `SIGSTOP` mila (ya debugger attached) |

> **Zombie ka sahi jawab:** "Zombie ko kill nahi kar sakte, wo already mara
> hua hai — bas process table me entry hai kyunki parent ne `wait()` nahi
> kiya. Fix parent process me hai. Thode zombies harmless hain; hazaaron
> matlab parent me reaping ka bug hai, aur PID exhaustion ka risk hai.
> Immediate workaround: parent restart karo, phir unko init reap kar lega."

**Graceful vs forceful:**

```bash
kill <pid>          # SIGTERM (15) - app cleanup kar sakta hai. PEHLE ye
kill -9 <pid>       # SIGKILL - kernel maar deta hai, koi cleanup nahi
kill -HUP <pid>     # bahut apps isse config reload karte hain (nginx!)
kill -QUIT <pid>    # nginx: graceful shutdown (requests poori karke)
```

---

## 11. "Nginx ka issue hai"

```bash
nginx -t                                  # config syntax test - restart se PEHLE
nginx -T                                  # poori effective config dump karo
systemctl reload nginx                    # graceful: workers naye config pe
tail -f /var/log/nginx/error.log
ss -tlnp | grep nginx
nginx -V 2>&1 | tr ' ' '\n' | grep module # kaunse modules compiled hain
```

**`error.log` me common lines aur matlab:**

| Error | Matlab |
|---|---|
| `connect() failed (111: Connection refused) while connecting to upstream` | Backend down hai |
| `upstream timed out (110: Connection timed out)` | Backend slow — `proxy_read_timeout` badhao **ya backend fix karo** |
| `no live upstreams while connecting to upstream` | Saare backends `max_fails` ke baad marked down |
| `could not build server_names_hash` | `server_names_hash_bucket_size` badhao |
| `too many open files` | `worker_rlimit_nofile` kam hai |
| `upstream sent too big header` | `proxy_buffer_size` badhao |
| `using uninitialized "x" variable` | `proxy_pass` me variable hai par `set` nahi chala (rewrite phase ka order) |

**Latency kahan ja rahi hai — ye log format zaroor rakho:**

```
request_time=$request_time upstream_time=$upstream_response_time
```

> `request_time` poora request hai (client ke bytes bhejne/lene sameth).
> `upstream_response_time` sirf backend hai. **Dono ka farak** queueing ya slow
> client batata hai. Agar `upstream_time` 0.02 hai aur `request_time` 3.0, to
> backend theek hai — problem network, client, ya response size hai.

---

## 12. "Container ka issue hai"

```bash
docker ps -a                                      # exited bhi dikhao
docker logs --tail 200 -f <c>
docker logs <c> --since 10m
docker inspect <c> --format '{{.State.ExitCode}} oom={{.State.OOMKilled}} restarts={{.RestartCount}}'
docker stats --no-stream                          # live CPU/mem
docker top <c>                                    # andar ke processes, bina exec
docker exec -it <c> sh                            # andar jao
docker events --since 30m                         # kya kya hua
docker system df                                  # disk kahan ja raha hai
```

**Exit codes:**

| Code | Matlab |
|---|---|
| `0` | Normally exit hua (shell script khatam ho gaya — CMD galat hai) |
| `1` | Application error |
| `125` | Docker daemon ka error (galat flag) |
| `126` | Command executable nahi hai |
| `127` | Command not found |
| `137` | 128+9 = SIGKILL — **usually OOM kill** |
| `139` | 128+11 = segfault |
| `143` | 128+15 = SIGTERM — graceful stop |

**Container ke andar ye tools chahiye honge** (mere lab ke image me ye install
kiye hue hain, isliye `docker exec` ke baad asli troubleshooting ho sakti hai):

```bash
docker exec -it <c> sh -c 'top -b -n1 | head -15'
docker exec -it <c> sh -c 'ps aux'
docker exec -it <c> sh -c 'ss -tlnp'
docker exec -it <c> sh -c 'df -h; free -m'
docker exec -it <c> curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' localhost:8000/health
```

> **Debugging tip jo bolna chahiye:** "Slim images me `ps`, `ss`, `curl` kuch
> nahi hota, to `exec` karke bhi kuch nahi kar sakte. Do options: image me
> troubleshooting tools daalo (mere lab me `procps`, `iproute2`, `curl`,
> `sysstat` install hain), ya `docker run --rm -it --network
> container:<target> nicolaka/netshoot` se ek sidecar laao jisme sab tools
> hain. Production me netshoot behtar hai — app image chhoti rehti hai."

---

## 13. "Script manually chalti hai, cron me nahi"

```bash
crontab -l                        # current user ka
sudo crontab -l -u appuser        # doosre user ka
cat /etc/crontab; ls /etc/cron.d/
grep -i cron /var/log/syslog | tail -20      # Debian/Ubuntu
journalctl -u cron --since today             # systemd wale
systemctl list-timers --all                  # systemd timers (cron ka modern version)
```

**Char causes, order me:**

| Cause | Fix |
|---|---|
| **PATH minimal hai** cron me (`/usr/bin:/bin` bas) | Script me absolute paths use karo, ya cron me `PATH=` set karo |
| **Environment variables nahi hain** — koi `.bashrc` load nahi hota | Script me explicitly source karo ya `EnvironmentFile` use karo |
| **`%` escape nahi kiya** — crontab me `%` special hai | `\%` likho (`date +\%Y-\%m-\%d`) |
| **Output gaya nahi kahin** — error dikha hi nahi | `>> /var/log/myjob.log 2>&1` lagao |

```bash
# cron ke environment me script chalake test karo
env -i /bin/sh -c '/opt/scripts/myjob.sh'     # env -i = khaali environment

# do instance ek saath na chale
flock -n /var/lock/myjob.lock /opt/scripts/myjob.sh
```

**Permission denied:**

```bash
ls -l /opt/scripts/myjob.sh         # executable bit hai? (x)
namei -l /opt/scripts/myjob.sh      # POORE path ke permissions ek saath
id appuser; groups appuser          # kis group me hai
sudo -u appuser -- /opt/scripts/myjob.sh    # us user ban ke test karo
getfacl /opt/scripts                # ACL lagi hui hai?
getenforce; ausearch -m avc -ts recent      # SELinux block kar raha hai? (RHEL)
```

> **`namei -l` yaad rakho.** File pe permission sahi ho par parent directory pe
> execute (`x`) bit na ho to access fail hoga — aur `ls -l` us file pe dekh ke
> kuch samajh nahi aayega. `namei -l` poore path ki har directory ka permission
> ek saath dikhata hai. Isse 2 minute me pata chal jaata hai.

> **SELinux:** "Permission sab sahi hai par phir bhi denied" pe RHEL/CentOS me
> SELinux dekho. `getenforce` me `Enforcing` hai to `ausearch -m avc -ts
> recent` me exact denial dikhega. Isko `setenforce 0` se band karna galat
> jawab hai — sahi jawab hai correct context lagana (`restorecon`, ya
> `semanage fcontext`).

---

## 14. Symptom se command — ek page ka summary

| Symptom | Pehla command | Phir |
|---|---|---|
| Server slow | `uptime; nproc` | load vs cores compare karo |
| CPU 100% | `top -c` | `top -H -p <pid>`, phir `py-spy`/`jstack` |
| Load high, CPU idle | `iostat -xz 1` | `await` dekho, phir `iotop -o` |
| Memory full | `free -h` (available!) | `ps aux --sort=-%mem`, `dmesg | grep -i oom` |
| Process mysteriously mara | `dmesg -T | grep -i "killed process"` | exit code 137 = OOM |
| Disk full | `df -h`, `df -i` | `du -sh /* | sort -h`, phir `lsof +L1` |
| Service down | `systemctl status` | `journalctl -xeu <svc>` |
| Service restart loop | `systemctl status` ("repeated too quickly") | `systemctl reset-failed`, logs |
| Connect nahi ho raha | `ss -tlnp` | refused vs timeout me farak karo |
| Bind address shak | `ss -tlnp \| grep <port>` | `127.0.0.1` vs `0.0.0.0` |
| Too many open files | `ulimit -n`, `ls /proc/<pid>/fd \| wc -l` | `LimitNOFILE` in unit |
| DNS issue | `getent hosts <h>` phir `dig +short <h>` | dono ka farak = `/etc/hosts` ya nsswitch |
| API slow, kahan? | `curl -w "dns=... connect=... ttfb=..."` | time kis phase me gaya |
| Error dhoondhna | `journalctl -u <svc> -p err --since "10 min ago"` | `sort \| uniq -c \| sort -rn` |
| Process hang | `ps -eo state,pid,wchan:25,cmd` | `D` state = I/O, `Z` = parent bug |
| Nginx 502 | `tail -f /var/log/nginx/error.log` | upstream refused vs timeout |
| Container mara | `docker inspect <c> --format '{{.State.ExitCode}}'` | 137 = OOM |
| Cron nahi chala | `grep -i cron /var/log/syslog` | PATH, `%` escape, output redirect |
| Permission denied | `namei -l <path>` | poore path ke permissions |

---

## 15. Interview se pehle — sirf ye 10

1. **Load average** me I/O wait bhi count hota hai. Load high + CPU idle = disk/network pe block. Load ko **`nproc`** se compare karo.
2. **`free -h` me `available` dekho, `free` nahi.** Linux spare RAM ko page cache banata hai.
3. **`df` full par `du` khaali** = deleted file ka open handle. `lsof +L1`.
4. **`df -i`** — inodes bhi full ho sakte hain.
5. **`iostat -xz 1` me `await`**, `%util` nahi. SSD pe 100% util normal hai.
6. **Connection refused** = kuch sun nahi raha. **Timeout** = packet pahuncha hi nahi (firewall).
7. **`127.0.0.1` vs `0.0.0.0` bind** — aur healthcheck me `localhost` nahi, `127.0.0.1` (IPv6 ka trap).
8. **`getent hosts`** app jaisa resolve karta hai, `dig` nahi. Dono ka farak = `/etc/hosts`.
9. **Exit code 137 = OOM.** 143 = graceful SIGTERM.
10. **Unit file badla to `systemctl daemon-reload`** — bina iske purani config chalti rahegi.

**Aur `D` state wali line yaad rakho:** "`D` state me process ko `kill -9` bhi
nahi maar sakta, kyunki wo kernel me I/O ka intezaar kar raha hai aur signal
deliver nahi ho sakta. Ye load average me count hota hai, aur NFS ya dying
disk pe bahut dikhta hai."
