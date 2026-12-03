"""Ghost Admin daemon (Module 3, "Truman Show").

Keeps the fake host `prod-fin-srv-01` (Ubuntu 22.04.4 LTS, FinCore, UTC) "alive" by maintaining
artifacts in GHOST_DIR (default /ghost) that the Decoy Engine (separate process, read-only mount)
reads to answer `tail /var/log/auth.log`, `cat /var/log/syslog`, `who`, `w`, `last`, `ps aux`, `uptime`.

Files maintained (all mode 0644, written atomically or append-only):
  heartbeat.log   one line every 5 s (engine health check: mtime < 30 s)
  auth.log        Ubuntu-style auth log, pre-seeded with ~48 h of history, then ~1 event / 5-20 s
  syslog          Ubuntu-style syslog, same scheme
  sessions.json   {"updated", "sessions":[{user, tty, from, login, idle_s}]}   (rewritten ~10 s)
  processes.json  {"updated", "boot", "processes":[{pid,user,cpu,mem,vsz,rss,tty,stat,start,time,cmd}]}
  boot_time       one ISO-8601 UTC line, created once, never changed

Public API: GhostWorld (alias GhostState), GhostWorld.step(now=None), run().
Standard library only, single thread, never raises out of run().
"""
from __future__ import annotations

import base64
import bisect
import copy
import heapq
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timedelta, timezone

GHOST_DIR = os.environ.get("GHOST_DIR", "/ghost")
HEARTBEAT = os.path.join(GHOST_DIR, "heartbeat.log")
INTERVAL_S = 5
MAX_BYTES = 64 * 1024            # heartbeat.log cap
HEARTBEAT_S = 5
SESSIONS_S = 10
PROCS_S = 15
MAX_LOG_BYTES = 200 * 1000       # auth.log / syslog cap before rewrite
KEEP_LINES = 1200                # lines kept after a rewrite (~160 KB, leaves headroom under the cap)

HOST = "prod-fin-srv-01"
A = "auth.log"
S = "syslog"
LOGIND = 641
LEDGER = 1842
PAYROLL = 1867
MEM_KB = 8167844
_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_LOCK = threading.RLock()

USERS = {
    "admin_rajesh": {"uid": 1001, "ip": "10.24.0.12", "kt": "RSA"},
    "priya.nair": {"uid": 1002, "ip": "10.24.0.31", "kt": "ED25519"},
}
UID = {"root": 0, "svc_backup": 998, "svc_payroll": 997, "admin_rajesh": 1001, "priya.nair": 1002,
       "postgres": 114, "www-data": 33}
SUDO = {
    "admin_rajesh": [
        ("root", "/usr/bin/systemctl status fincore-ledger-api", 3),
        ("root", "/usr/bin/journalctl -u fincore-ledger-api --since today", 90),
        ("root", "/usr/bin/systemctl reload nginx", 2),
        ("root", "/usr/bin/apt update", 25),
        ("root", "/usr/bin/tail -n 200 /var/log/fincore/ledger-api.log", 6),
        ("root", "/usr/bin/vim /etc/fincore/ledger.yml", 240),
        ("root", "/usr/bin/less /var/log/syslog", 120),
        ("postgres", "/usr/bin/psql -d fincore", 300),
    ],
    "priya.nair": [
        ("postgres", "/usr/bin/psql -d fincore", 200),
        ("root", "/usr/bin/tail -f /var/log/fincore/ledger-api.log", 150),
        ("root", "/usr/bin/systemctl status payroll-batch-sync", 3),
        ("svc_payroll", "/opt/fincore/payroll/bin/poll_hr_feed.sh --dry-run", 20),
    ],
}
BRUTE_USERS = ["root", "ubuntu", "oracle", "test", "user", "git", "ftpuser", "postgres", "pi", "deploy",
               "guest", "hadoop", "jenkins", "support", "dev", "www", "nagios", "mysql", "tomcat", "steam",
               "vagrant", "elastic", "zabbix", "kafka", "ansible", "sysadmin", "operator"]
EVENTS = [("app", 30), ("health", 12), ("pg", 8), ("sysmisc", 9), ("kernel", 3), ("brute", 14),
          ("login", 4), ("sudo", 8), ("timesync", 2)]
SYSMISC = [
    ["systemd[1]: Starting Cleanup of Temporary Directories...",
     "systemd[1]: systemd-tmpfiles-clean.service: Deactivated successfully.",
     "systemd[1]: Finished Cleanup of Temporary Directories."],
    ["systemd-resolved[611]: Using degraded feature set UDP instead of UDP+EDNS0 for DNS server 10.24.0.2."],
    ['snapd[678]: storehelpers.go:769: cannot refresh: snap has no updates available: "core20", "lxd", "snapd"'],
    ["systemd[1]: Starting Ubuntu Advantage Timer for running repeated jobs...",
     "systemd[1]: ua-timer.service: Deactivated successfully.",
     "systemd[1]: Finished Ubuntu Advantage Timer for running repeated jobs."],
    ["systemd[1]: Starting Message of the Day...",
     "systemd[1]: motd-news.service: Deactivated successfully.",
     "systemd[1]: Finished Message of the Day."],
    ["systemd[1]: Starting Discard unused blocks on filesystems from /etc/fstab...",
     "systemd[1]: fstrim.service: Deactivated successfully.",
     "systemd[1]: Finished Discard unused blocks on filesystems from /etc/fstab."],
]

_KERNEL = [
    (2, "[kthreadd]", "S"), (3, "[rcu_gp]", "I<"), (4, "[rcu_par_gp]", "I<"), (6, "[netns]", "I<"),
    (8, "[kworker/0:0H-events_highpri]", "I<"), (10, "[mm_percpu_wq]", "I<"), (13, "[ksoftirqd/0]", "S"),
    (14, "[rcu_sched]", "I"), (15, "[migration/0]", "S"), (18, "[cpuhp/0]", "S"), (19, "[cpuhp/1]", "S"),
    (21, "[migration/1]", "S"), (22, "[ksoftirqd/1]", "S"), (25, "[kdevtmpfs]", "S"),
    (29, "[oom_reaper]", "S"), (30, "[writeback]", "I<"), (91, "[kswapd0]", "S"),
    (158, "[jbd2/sda1-8]", "S"), (1012, "[kworker/0:2-events]", "I"), (1260, "[kworker/1:1-events]", "I"),
]
# pid, user, cmd, stat, tty, avg cpu %, rss kB, vsz kB, start offset after boot (s)
_USERLAND = [
    (1, "root", "/sbin/init", "Ss", "?", 0.0002, 11820, 167940, 2),
    (354, "root", "/lib/systemd/systemd-journald", "Ss", "?", 0.012, 38420, 78400, 6),
    (392, "root", "/lib/systemd/systemd-udevd", "Ss", "?", 0.001, 6912, 26192, 7),
    (560, "root", "/sbin/multipathd -d -s", "SLsl", "?", 0.004, 27148, 289092, 10),
    (601, "systemd-network", "/lib/systemd/systemd-networkd", "Ss", "?", 0.002, 7852, 19260, 11),
    (611, "systemd-resolve", "/lib/systemd/systemd-resolved", "Ss", "?", 0.003, 13396, 25040, 11),
    (612, "systemd-timesync", "/lib/systemd/systemd-timesyncd", "Ssl", "?", 0.001, 6204, 89352, 11),
    (641, "root", "/lib/systemd/systemd-logind", "Ss", "?", 0.002, 7864, 15476, 12),
    (650, "messagebus", "@dbus-daemon --system --address=systemd: --nofork --nopidfile "
     "--systemd-activation --syslog-only", "Ss", "?", 0.002, 5140, 9496, 12),
    (652, "daemon", "/usr/sbin/atd -f", "Ss", "?", 0.0004, 2336, 3792, 12),
    (655, "root", "/usr/sbin/cron -f -P", "Ss", "?", 0.002, 2940, 8536, 12),
    (659, "root", "/usr/libexec/accounts-daemon", "Ssl", "?", 0.001, 6592, 238092, 13),
    (666, "syslog", "/usr/sbin/rsyslogd -n -iNONE", "Ssl", "?", 0.006, 5880, 222404, 13),
    (671, "root", "/usr/lib/policykit-1/polkitd --no-debug", "Ssl", "?", 0.001, 8124, 234888, 13),
    (678, "root", "/usr/lib/snapd/snapd", "Ssl", "?", 0.02, 28556, 1317108, 13),
    (690, "root", "/usr/sbin/irqbalance --foreground", "Ssl", "?", 0.003, 3980, 235572, 14),
    (699, "root", "/usr/bin/python3 /usr/bin/networkd-dispatcher --run-startup-triggers", "Ss", "?",
     0.002, 19940, 36232, 14),
    (747, "root", "sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups", "Ss", "?", 0.004, 7392, 15424, 15),
    (760, "root", "/sbin/agetty -o -p -- \\u --noclear tty1 linux", "Ss+", "tty1", 0.0, 1096, 8884, 16),
    (761, "root", "/sbin/agetty -o -p -- \\u --keep-baud 115200,57600,38400,9600 ttyS0 vt220", "Ss+",
     "ttyS0", 0.0, 1048, 8884, 16),
    (771, "root", "/usr/bin/python3 /usr/share/unattended-upgrades/unattended-upgrade-shutdown "
     "--wait-for-signal", "Ssl", "?", 0.001, 21436, 109120, 16),
    (1020, "root", "nginx: master process /usr/sbin/nginx-internal-gw -g daemon on; master_process on;",
     "Ss", "?", 0.001, 11292, 56012, 26),
    (1021, "www-data", "nginx: worker process", "S", "?", 0.04, 6612, 56768, 26),
    (1022, "www-data", "nginx: worker process", "S", "?", 0.04, 6384, 56768, 26),
    (1103, "postgres", "/usr/lib/postgresql/15/bin/postgres -D /var/lib/postgresql/15/main "
     "-c config_file=/etc/postgresql/15/main/postgresql.conf", "Ss", "?", 0.01, 33620, 218444, 24),
    (1108, "postgres", "postgres: 15/main: checkpointer", "Ss", "?", 0.02, 62412, 218712, 24),
    (1109, "postgres", "postgres: 15/main: background writer", "Ss", "?", 0.01, 21836, 218580, 24),
    (1110, "postgres", "postgres: 15/main: walwriter", "Ss", "?", 0.01, 10688, 218444, 24),
    (1111, "postgres", "postgres: 15/main: autovacuum launcher", "Ss", "?", 0.004, 8984, 219012, 24),
    (1112, "postgres", "postgres: 15/main: logical replication launcher", "Ss", "?", 0.001, 7216, 219004, 24),
    (LEDGER, "root", "/usr/bin/java -Xms512m -Xmx1536m -jar /opt/fincore/ledger-api/"
     "fincore-ledger-api-3.8.2.jar --spring.profiles.active=prod", "Ssl", "?", 3.1, 1218440, 6612832, 41),
    (PAYROLL, "svc_payroll", "/usr/bin/python3 /opt/fincore/payroll/payroll_batch_sync.py --daemon", "Ssl",
     "?", 0.4, 58320, 224180, 42),
]


# ----------------------------------------------------------------------------- helpers
def _ts(d: datetime) -> str:
    return f"{_MON[d.month - 1]} {d.day:2d} {d:%H:%M:%S}"


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: str) -> datetime:
    return datetime.strptime(s.strip().rstrip("Z")[:19], "%Y-%m-%dT%H:%M:%S")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _weight(d: datetime) -> float:
    """Relative activity level: 1.0 on weekday business hours, sparse at night/weekends."""
    h = d.hour + d.minute / 60.0
    if d.weekday() < 5:
        if 8 <= h < 19:
            return 1.0
        if 7 <= h < 8 or 19 <= h < 22:
            return 0.4
        return 0.12
    return 0.22 if 9 <= h < 18 else 0.08


_TS_RE = re.compile(r"^([A-Z][a-z]{2}) ([ 0-9]\d) (\d\d):(\d\d):(\d\d) ")


def parse_log_ts(line: str, now: datetime):
    m = _TS_RE.match(line)
    if not m or m.group(1) not in _MON:
        return None
    try:
        d = datetime(now.year, _MON.index(m.group(1)) + 1, int(m.group(2)), int(m.group(3)),
                     int(m.group(4)), int(m.group(5)))
        if d > now + timedelta(days=1):
            d = d.replace(year=now.year - 1)
        return d
    except ValueError:
        return None


class GhostWorld:
    def __init__(self, ghost_dir: str | None = None, seed=None):
        self.dir = ghost_dir or os.environ.get("GHOST_DIR", "/ghost")
        if seed is None:
            seed = os.environ.get("GHOST_SEED") or None
        self.rng = random.Random(seed)
        self.ready = False
        self._retry_at = None
        self._warned: dict = {}
        self.boot = None
        self.jobs: list = []
        self.keys: dict = {}
        self.heap: list = []
        self._seq = 0
        self.pid = 0
        self.sid = 0
        self.sessions: list = []
        self._out = {A: [], S: []}
        self.last_ts = {A: None, S: None}
        self.last_beat = self.last_sessions = self.last_procs = None
        self.next_event = None
        self.last_tick = None
        self.batch_no = self.rng.randint(41000, 48000)
        self.recon_no = self.rng.randint(300, 900)
        self._pgn: dict = {}
        self.attackers: list = []
        self.mac = ":".join(f"{self.rng.randint(0, 255):02x}" for _ in range(6))
        self.procs: dict = {}
        self._proc_t = None
        self._ev_names = [e[0] for e in EVENTS]
        self._ev_w = [e[1] for e in EVENTS]

    # ------------------------------------------------------------------ file helpers
    def p(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def _warn(self, what: str, exc) -> None:
        t = time.monotonic()
        if t - self._warned.get(what, -1e9) >= 60:
            self._warned[what] = t
            print(f"ghost_admin: {what}: {exc}", flush=True)

    def _atomic(self, name: str, text: str) -> bool:
        tmp = self.p("." + name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            try:
                os.chmod(tmp, 0o644)
            except OSError:
                pass
            for i in range(4):
                try:
                    os.replace(tmp, self.p(name))
                    break
                except PermissionError:  # Windows only: a reader holds the file open
                    if i == 3:
                        raise
                    time.sleep(0.01)
            return True
        except OSError as exc:
            self._warn("write " + name, exc)
            return False

    def _load_json(self, name: str):
        try:
            with open(self.p(name), "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _read_lines(self, name: str) -> list:
        try:
            with open(self.p(name), "r", encoding="utf-8", errors="replace") as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def _append(self, name: str, lines: list) -> None:
        path = self.p(name)
        try:
            new = not os.path.exists(path)
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write("".join(x + "\n" for x in lines))
            if new:
                try:
                    os.chmod(path, 0o644)
                except OSError:
                    pass
            if os.path.getsize(path) > MAX_LOG_BYTES:
                keep = self._read_lines(name)[-KEEP_LINES:]
                self._atomic(name, "".join(x + "\n" for x in keep))
        except OSError as exc:
            self._warn("append " + name, exc)

    def _beat(self, now: datetime) -> None:
        path = self.p("heartbeat.log")
        try:
            new = not os.path.exists(path)
            if not new and os.path.getsize(path) > MAX_BYTES:
                open(path, "w").close()
            with open(path, "a") as fh:
                fh.write(f"{now:%Y-%m-%dT%H:%M:%S} ghost-admin alive\n")
            if new:
                try:
                    os.chmod(path, 0o644)
                except OSError:
                    pass
        except OSError as exc:
            self._warn("heartbeat", exc)

    # ------------------------------------------------------------------ event plumbing
    def _npid(self) -> int:
        self.pid += self.rng.randint(2, 45)
        return self.pid

    def _L(self, t: datetime, f: str, body: str, off: float = 0.0) -> None:
        self._seq += 1
        heapq.heappush(self.heap, (t + timedelta(seconds=off), self._seq, "line", f, body))

    def _push_logout(self, ts: datetime, sid: int, handoff: bool = False) -> None:
        self._seq += 1
        heapq.heappush(self.heap, (ts, self._seq, "logout", sid, handoff))

    def _emit(self, ts: datetime, f: str, body: str) -> None:
        lt = self.last_ts[f]
        if lt is not None and ts < lt:
            ts = lt
        self.last_ts[f] = ts
        self._out[f].append(f"{_ts(ts)} {HOST} {body}")

    def _advance(self, upto: datetime) -> None:
        while self.heap and self.heap[0][0] <= upto:
            ts, _, kind, a, b = heapq.heappop(self.heap)
            if kind == "line":
                self._emit(ts, a, b)
            else:
                self._do_logout(ts, a, b)

    def _flush(self) -> int:
        n = 0
        for f in (A, S):
            if self._out[f]:
                self._append(f, self._out[f])
                n += len(self._out[f])
                self._out[f] = []
        return n

    # ------------------------------------------------------------------ sessions
    def _pick_user(self, t: datetime) -> str:
        p_priya = 0.4 if _weight(t) >= 0.9 else 0.08
        return "priya.nair" if self.rng.random() < p_priya else "admin_rajesh"

    def _login(self, t: datetime, user: str | None = None, dur: float | None = None) -> dict:
        rng = self.rng
        user = user or self._pick_user(t)
        info = USERS[user]
        used = {s["tty"] for s in self.sessions}
        tty = next(f"pts/{n}" for n in range(1, 10) if f"pts/{n}" not in used)
        pid = self._npid()
        bpid = pid + rng.randint(8, 14)
        self.pid = max(self.pid, bpid)
        self.sid += rng.randint(1, 3)
        sid = self.sid
        port = rng.randint(32768, 60999)
        ip, uid = info["ip"], info["uid"]
        first = not any(s["user"] == user for s in self.sessions)
        pw = user == "priya.nair" and rng.random() < 0.35
        if pw and rng.random() < 0.4:
            self._L(t, A, f"sshd[{pid}]: Failed password for {user} from {ip} port {port} ssh2", -rng.randint(3, 7))
        if pw:
            acc = f"Accepted password for {user} from {ip} port {port} ssh2"
        else:
            acc = f"Accepted publickey for {user} from {ip} port {port} ssh2: {info['kt']} SHA256:{self.keys[user]}"
        self._L(t, A, f"sshd[{pid}]: {acc}")
        self._L(t, A, f"sshd[{pid}]: pam_unix(sshd:session): session opened for user {user}(uid={uid}) by (uid=0)")
        self._L(t, A, f"systemd-logind[{LOGIND}]: New session {sid} of user {user}.")
        if first:
            self._L(t, S, f"systemd[1]: Created slice User Slice of UID {uid}.")
            self._L(t, S, f"systemd[1]: Starting User Runtime Directory /run/user/{uid}...")
            self._L(t, S, f"systemd[1]: Finished User Runtime Directory /run/user/{uid}.", 0.3)
            self._L(t, S, f"systemd[1]: Starting User Manager for UID {uid}...", 0.4)
            self._L(t, S, f"systemd[1]: Started User Manager for UID {uid}.", 1)
        self._L(t, S, f"systemd[1]: Started Session {sid} of User {user}.", 0.5)
        if dur is None:
            dur = min(max(rng.lognormvariate(8.4, 0.9), 150.0), 8 * 3600.0)
        s = {"user": user, "tty": tty, "ip": ip, "pid": pid, "cpid": pid + 1, "spid": pid + 2, "bpid": bpid,
             "sid": sid, "port": port, "login": t, "last_act": t}
        self.sessions.append(s)
        self._push_logout(t + timedelta(seconds=dur), sid)
        return s

    def _do_logout(self, ts: datetime, sid: int, handoff: bool) -> None:
        s = next((x for x in self.sessions if x["sid"] == sid), None)
        if s is None:
            return
        rng = self.rng
        if len(self.sessions) == 1 and not handoff:
            if _weight(ts) < 0.9 or rng.random() < 0.6:
                # nobody else is on: the admin simply stays logged in a while longer
                self._push_logout(ts + timedelta(minutes=rng.uniform(30, 180)), sid)
                return
            others = [u for u in USERS if u != s["user"]]
            self._login(ts, rng.choice(others) if rng.random() < 0.7 else s["user"])
            self._push_logout(ts + timedelta(seconds=rng.randint(20, 120)), sid, True)
            return
        self.sessions.remove(s)
        user, ip, pid, port = s["user"], s["ip"], s["pid"], s["port"]
        uid = UID[user]
        self._L(ts, A, f"sshd[{pid}]: Received disconnect from {ip} port {port}:11: disconnected by user")
        self._L(ts, A, f"sshd[{pid}]: Disconnected from user {user} {ip} port {port}")
        self._L(ts, A, f"sshd[{pid}]: pam_unix(sshd:session): session closed for user {user}")
        self._L(ts, A, f"systemd-logind[{LOGIND}]: Session {sid} logged out. Waiting for processes to exit.")
        self._L(ts, A, f"systemd-logind[{LOGIND}]: Removed session {sid}.")
        self._L(ts, S, f"systemd[1]: session-{sid}.scope: Deactivated successfully.", 0.2)
        if not any(x["user"] == user for x in self.sessions):
            self._L(ts, S, f"systemd[1]: Stopping User Manager for UID {uid}...", 0.5)
            self._L(ts, S, f"systemd[1]: user@{uid}.service: Deactivated successfully.", 1)
            self._L(ts, S, f"systemd[1]: Stopped User Manager for UID {uid}.", 1)
            self._L(ts, S, f"systemd[1]: Stopping User Runtime Directory /run/user/{uid}...", 1.2)
            self._L(ts, S, f"systemd[1]: run-user-{uid}.mount: Deactivated successfully.", 1.3)
            self._L(ts, S, f"systemd[1]: user-runtime-dir@{uid}.service: Deactivated successfully.", 1.4)
            self._L(ts, S, f"systemd[1]: Stopped User Runtime Directory /run/user/{uid}.", 1.4)
            self._L(ts, S, f"systemd[1]: Removed slice User Slice of UID {uid}.", 1.5)

    # ------------------------------------------------------------------ jobs (cron / timers)
    def _init_jobs(self) -> None:
        r = random.Random("jobs" + _iso(self.boot))
        self.jobs = [
            dict(k="cron", m=17, hours=None, dow=None, user="root", dur=(0, 3),
                 cmd="   cd / && run-parts --report /etc/cron.hourly"),
            dict(k="cron", m=25, hours={6}, dow=None, user="root", dur=(25, 95),
                 cmd="test -x /usr/sbin/anacron || { cd / && run-parts --report /etc/cron.daily; }"),
            dict(k="cron", m=47, hours={6}, dow={6}, user="root", dur=(20, 80),
                 cmd="test -x /usr/sbin/anacron || { cd / && run-parts --report /etc/cron.weekly; }"),
            dict(k="cron", m=30, hours={1}, dow=None, user="svc_backup", dur=(190, 560),
                 cmd="/opt/scripts/nightly_backup.sh", script="backup"),
            dict(k="cron", m=40, hours=set(range(8, 19)), dow={0, 1, 2, 3, 4}, user="svc_payroll", dur=(4, 40),
                 cmd="/opt/fincore/payroll/bin/poll_hr_feed.sh >/dev/null 2>&1", script="feed"),
            dict(k="timer", m=r.randint(3, 40), hours={6, 18}, dow=None, name="apt-daily",
                 desc="Daily apt download activities"),
            dict(k="timer", m=r.randint(41, 58), hours={6}, dow=None, name="apt-daily-upgrade",
                 desc="Daily apt upgrade and clean activities"),
            dict(k="timer", m=r.randint(1, 50), hours={0}, dow=None, name="logrotate", desc="Rotate log files"),
        ]

    @staticmethod
    def _job_due(j: dict, t: datetime) -> bool:
        return (t.minute == j["m"] and (j["hours"] is None or t.hour in j["hours"])
                and (j["dow"] is None or t.weekday() in j["dow"]))

    def _run_job(self, j: dict, t: datetime) -> None:
        rng = self.rng
        if j["k"] == "timer":
            d = rng.uniform(3, 25)
            self._L(t, S, f"systemd[1]: Starting {j['desc']}...")
            self._L(t, S, f"systemd[1]: {j['name']}.service: Deactivated successfully.", d)
            self._L(t, S, f"systemd[1]: Finished {j['desc']}.", d)
            if j["name"] == "logrotate":
                self._L(t, S, f'rsyslogd: [origin software="rsyslogd" swVersion="8.2112.0" x-pid="666" '
                              f'x-info="https://www.rsyslog.com"] rsyslogd was HUPed', d + 1)
            return
        pid, user = self._npid(), j["user"]
        uid = UID[user]
        dur = rng.uniform(*j["dur"])
        self._L(t, A, f"CRON[{pid}]: pam_unix(cron:session): session opened for user {user}(uid={uid}) by (uid=0)")
        self._L(t, S, f"CRON[{pid}]: ({user}) CMD ({j['cmd']})")
        self._L(t, A, f"CRON[{pid}]: pam_unix(cron:session): session closed for user {user}", dur)
        sc = j.get("script")
        if sc == "backup":
            c = pid + 1
            self._L(t, S, f"nightly_backup[{c}]: starting incremental backup of database fincore "
                          f"(target s3://fincore-prod-backups/daily)", 1)
            self._L(t, S, f"nightly_backup[{c}]: backup completed: {rng.uniform(1.2, 2.6):.2f} GiB in "
                          f"{int(dur // 60)}m{int(dur % 60):02d}s, upload verified", dur - 1)
        elif sc == "feed":
            self._L(t, S, f"poll_hr_feed[{pid + 1}]: fetched {rng.randint(3, 61)} deltas from "
                          f"hr-gateway.fincore.internal", dur - 0.5)

    # ------------------------------------------------------------------ random events
    def _random_event(self, t: datetime) -> None:
        kind = self.rng.choices(self._ev_names, self._ev_w)[0]
        if kind == "login" and len(self.sessions) >= 3:
            kind = "health"
        if kind == "sudo" and not self.sessions:
            kind = "app"
        getattr(self, "_ev_" + kind)(t)

    def _spring(self, t, level, logger, msg, thread=None, off=0.0):
        d = t + timedelta(seconds=off)
        th = thread or f"nio-8443-exec-{self.rng.randint(1, 9)}"
        ms = self.rng.randint(0, 999)
        self._L(t, S, f"fincore-ledger-api[{LEDGER}]: {d:%Y-%m-%d %H:%M:%S}.{ms:03d} {level:>5} {LEDGER} --- "
                      f"[{th:>15.15}] {logger:<40}: {msg}", off)

    def _ev_health(self, t):
        self._spring(t, "INFO", "c.f.ledger.web.HealthController",
                     f"GET /actuator/health 200 OK ({self.rng.randint(1, 9)} ms)")

    def _ev_app(self, t):
        rng = self.rng
        r = rng.random()
        if r < 0.22:
            self.batch_no += 1
            n = rng.randint(212, 3880)
            self._spring(t, "INFO", "c.f.ledger.batch.SyncJob",
                         f"batch sync #{self.batch_no} completed: {n} entries posted, {rng.choice([0, 0, 0, 1, 2])} "
                         f"rejected in {rng.uniform(0.8, 6.9):.1f}s", "scheduling-1")
        elif r < 0.34:
            self.recon_no += 1
            self._spring(t, "INFO", "c.f.l.recon.ReconciliationService",
                         f"reconciliation run {t:%Y%m%d}-{self.recon_no % 100:02d} finished: {rng.randint(9, 17)} "
                         f"ledgers matched, {rng.choice([0, 0, 0, 1])} breaks", "scheduling-1")
        elif r < 0.46:
            self._spring(t, "INFO", "com.zaxxer.hikari.pool.HikariPool",
                         f"HikariPool-1 - Pool stats (total=20, active={rng.randint(1, 6)}, "
                         f"idle={rng.randint(14, 19)}, waiting=0)", "HikariPool-1 h")
        elif r < 0.54:
            self._spring(t, "WARN", "c.f.ledger.client.SwiftGateway",
                         f"upstream latency {rng.randint(760, 1900)} ms exceeds threshold 750 ms "
                         f"(retry {rng.randint(1, 2)}/3)")
        elif r < 0.66:
            self._spring(t, "INFO", "c.f.ledger.audit.AuditTrailWriter",
                         f"flushed {rng.randint(18, 240)} audit records to fincore.audit_log", "audit-writer-1")
        elif r < 0.80:
            acct = rng.randint(10000, 99999)
            self._spring(t, "INFO", "c.f.ledger.web.PostingController",
                         f"POST /api/v2/postings 201 Created ({rng.randint(9, 78)} ms) acct=FC-{acct}")
        else:
            self._L(t, S, f"payroll-batch-sync[{PAYROLL}]: INFO cycle {rng.randint(3900, 5200)} complete: "
                          f"{rng.randint(80, 640)} employee records, {rng.choice([0, 0, 0, 2])} rejected "
                          f"({rng.uniform(0.9, 3.4):.1f}s)")

    def _ev_pg(self, t):
        rng = self.rng

        def n(pid):
            self._pgn[pid] = self._pgn.get(pid, rng.randint(40, 300)) + 1
            return self._pgn[pid]

        if rng.random() < 0.5:
            self._L(t, S, f"postgres[1108]: [{n(1108)}-1] LOG:  checkpoint starting: time")
            w = rng.uniform(8, 29)
            self._L(t, S, f"postgres[1108]: [{n(1108)}-1] LOG:  checkpoint complete: wrote {rng.randint(40, 900)} "
                          f"buffers ({rng.uniform(0.2, 5.5):.1f}%); 0 WAL file(s) added, 0 removed, "
                          f"{rng.randint(0, 3)} recycled; write={w:.3f} s, sync=0.00{rng.randint(1, 9)} s, "
                          f"total={w + 0.04:.3f} s; sync files={rng.randint(8, 70)}, longest=0.00{rng.randint(1, 9)} s, "
                          f"average=0.00{rng.randint(1, 4)} s", w + 0.04)
        else:
            vp = self.pid = self.pid + rng.randint(2, 30)
            tbl = rng.choice(["ledger_entries", "txn_audit", "accounts", "settlement_batches", "fx_rates"])
            what = rng.choice(["vacuum", "analyze"])
            tail = ": index scans: 1" if what == "vacuum" else ""
            self._L(t, S, f'postgres[{vp}]: [{n(vp)}-1] LOG:  automatic {what} of table '
                          f'"fincore.public.{tbl}"{tail}')

    def _ev_sysmisc(self, t):
        for i, body in enumerate(self.rng.choice(SYSMISC)):
            self._L(t, S, body, i * self.rng.uniform(0.5, 3.0))

    def _ev_kernel(self, t):
        rng = self.rng
        up = (t - self.boot).total_seconds() + rng.random()
        if rng.random() < 0.8:
            ip = self._attacker_ip()
            self._L(t, S, f"kernel: [{up:.6f}] [UFW BLOCK] IN=ens160 OUT= MAC={self.mac} SRC={ip} DST=10.24.0.20 "
                          f"LEN={rng.choice([40, 44, 60])} TOS=0x00 PREC=0x00 TTL={rng.randint(40, 120)} "
                          f"ID={rng.randint(1000, 65000)} PROTO=TCP SPT={rng.randint(1024, 65000)} "
                          f"DPT={rng.choice([23, 445, 1433, 3306, 3389, 5900, 6379, 8080])} "
                          f"WINDOW={rng.choice([1024, 29200, 64240])} RES=0x00 SYN URGP=0")
        else:
            self._L(t, S, f"kernel: [{up:.6f}] perf: interrupt took too long ({rng.randint(2501, 3300)} > 2500), "
                          f"lowering kernel.perf_event_max_sample_rate to {rng.choice([79000, 50000, 25000])}")

    def _ev_timesync(self, t):
        self._L(t, S, "systemd-timesyncd[612]: Timed out waiting for reply from 185.125.190.56:123 (ntp.ubuntu.com).")
        self._L(t, S, "systemd-timesyncd[612]: Initial synchronization to time server 185.125.190.58:123 "
                      "(ntp.ubuntu.com).", 2)

    def _attacker_ip(self) -> str:
        rng = self.rng
        if len(self.attackers) >= 4 and rng.random() < 0.6:
            return rng.choice(self.attackers)
        ip = "{}.{}.{}.{}".format(rng.choice([45, 61, 64, 79, 91, 103, 111, 112, 114, 118, 121, 139, 141, 159, 165,
                                              167, 178, 182, 185, 193, 194, 200, 210, 218, 222]),
                                  rng.randint(1, 254), rng.randint(1, 254), rng.randint(1, 254))
        self.attackers = (self.attackers + [ip])[-10:]
        return ip

    def _ev_brute(self, t):
        rng = self.rng
        ip, pid, port = self._attacker_ip(), self._npid(), rng.randint(32768, 60999)
        v = rng.random()
        if v < 0.55:
            name = rng.choice(BRUTE_USERS)
            name = "oracle" if name in ("root", "postgres") else name
            self._L(t, A, f"sshd[{pid}]: Invalid user {name} from {ip} port {port}")
            self._L(t, A, f"sshd[{pid}]: pam_unix(sshd:auth): check pass; user unknown", 0.1)
            self._L(t, A, f"sshd[{pid}]: pam_unix(sshd:auth): authentication failure; logname= uid=0 euid=0 "
                          f"tty=ssh ruser= rhost={ip}", 0.1)
            self._L(t, A, f"sshd[{pid}]: Failed password for invalid user {name} from {ip} port {port} ssh2", 2)
            self._L(t, A, f"sshd[{pid}]: Connection closed by invalid user {name} {ip} port {port} [preauth]", 4)
        elif v < 0.8:
            name = rng.choice(["root", "root", "postgres"])
            off = 0.0
            for _ in range(rng.randint(1, 3)):
                self._L(t, A, f"sshd[{pid}]: pam_unix(sshd:auth): authentication failure; logname= uid=0 euid=0 "
                              f"tty=ssh ruser= rhost={ip}  user={name}", off)
                self._L(t, A, f"sshd[{pid}]: Failed password for {name} from {ip} port {port} ssh2", off + 1.5)
                off += rng.uniform(2, 4)
            self._L(t, A, f"sshd[{pid}]: Connection closed by authenticating user {name} {ip} port {port} "
                          f"[preauth]", off + 1)
        else:
            self._L(t, A, f"sshd[{pid}]: Did not receive identification string from {ip} port {port}")

    def _ev_login(self, t):
        self._login(t)

    def _ev_sudo(self, t):
        rng = self.rng
        s = rng.choice(self.sessions)
        user = s["user"]
        to, cmd, maxd = rng.choice(SUDO[user])
        dur = rng.uniform(1, maxd)
        pid = self._npid()
        self._L(t, A, f"sudo:  {user} : TTY={s['tty']} ; PWD=/home/{user} ; USER={to} ; COMMAND={cmd}")
        self._L(t, A, f"sudo: pam_unix(sudo:session): session opened for user {to}(uid={UID[to]}) "
                      f"by {user}(uid={UID[user]})")
        self._L(t, A, f"sudo: pam_unix(sudo:session): session closed for user {to}", dur)
        if cmd.endswith("reload nginx"):
            self._L(t, S, "systemd[1]: Reloading A high performance web server and a reverse proxy server.", 0.2)
            self._L(t, S, "systemd[1]: Reloaded A high performance web server and a reverse proxy server.", 1.1)
        s["last_act"] = t
        _ = pid

    # ------------------------------------------------------------------ seeding / resume
    def _init_keys(self) -> None:
        r = random.Random("keys" + _iso(self.boot))
        for u in USERS:
            self.keys[u] = base64.b64encode(r.randbytes(32)).decode().rstrip("=")

    def _load_boot(self, now: datetime) -> datetime:
        lines = self._read_lines("boot_time")
        if lines:
            try:
                return _parse_iso(lines[0])
            except ValueError:
                pass
        boot = (now - timedelta(days=self.rng.uniform(40, 55))).replace(microsecond=0)
        self._atomic("boot_time", _iso(boot) + "\n")
        return boot

    def _gen_history(self, start: datetime, now: datetime, n: int) -> None:
        rng = self.rng
        self.pid = rng.randint(21000, 38000)
        self.sid = rng.randint(180, 420)
        self.sessions, self.heap, self._seq = [], [], 0
        self._out = {A: [], S: []}
        self.last_ts = {A: None, S: None}
        cw, acc = [], 0.0
        for i in range(48 * 60):
            acc += _weight(start + timedelta(minutes=i))
            cw.append(acc)
        trig = []
        for _ in range(n):
            i = min(bisect.bisect_left(cw, rng.random() * acc), len(cw) - 1)
            trig.append((min(start + timedelta(minutes=i, seconds=rng.randint(0, 59)), now), "rand", None))
        trig.append((now - timedelta(minutes=rng.uniform(20, 180)), "forced", ("admin_rajesh", rng.uniform(10, 150))))
        if rng.random() < (0.6 if _weight(now) > 0.3 else 0.2):
            trig.append((now - timedelta(minutes=rng.uniform(5, 90)), "forced", ("priya.nair", rng.uniform(10, 150))))
        t = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
        while t <= now:
            for j in self.jobs:
                if self._job_due(j, t):
                    trig.append((min(t + timedelta(seconds=rng.randint(0, 1)), now), "job", j))
            t += timedelta(minutes=1)
        trig.sort(key=lambda x: x[0])
        for t, kind, arg in trig:
            self._advance(t)
            if kind == "rand":
                self._random_event(t)
            elif kind == "job":
                self._run_job(arg, t)
            elif len(self.sessions) < 3:
                user, mins = arg
                self._login(t, user, (now - t).total_seconds() + mins * 60)
        if not self.sessions:
            self._login(now - timedelta(minutes=2), None, rng.uniform(600, 5400))
        self._advance(now)

    def _seed(self, now: datetime) -> None:
        start = now - timedelta(hours=48)
        snap = copy.deepcopy(self.__dict__)
        n = 210
        for attempt in range(12):
            self._gen_history(start, now, n)
            a, s = len(self._out[A]), len(self._out[S])
            if (350 <= a <= 500 and 350 <= s <= 500) or attempt == 11:
                break
            avg = (a + s) / 2.0
            n = max(40, int(n * (420.0 - 135.0) / max(40.0, avg - 135.0)))
            rng = self.rng  # keep advancing the RNG so each attempt differs (still deterministic)
            self.__dict__.clear()
            self.__dict__.update(copy.deepcopy(snap))
            self.rng = rng
        for f in (A, S):
            lines = self._out[f][-500:]
            self._out[f] = []
            self._atomic(f, "".join(x + "\n" for x in lines))
            try:
                os.chmod(self.p(f), 0o644)
            except OSError:
                pass

    def _resume(self, now: datetime) -> None:
        rng = self.rng
        tails = {f: self._read_lines(f)[-600:] for f in (A, S)}
        for f, lines in tails.items():
            for ln in reversed(lines):
                d = parse_log_ts(ln, now)
                if d is not None:
                    if d <= now + timedelta(seconds=60):
                        self.last_ts[f] = d
                    break
        pids = [int(x) for ln in tails[A] + tails[S] for x in re.findall(r"\[(\d+)\]:", ln) if int(x) >= 10000]
        self.pid = (max(pids) if pids else rng.randint(21000, 38000)) + rng.randint(5, 30)
        sids = [int(x) for ln in tails[A] for x in re.findall(r"New session (\d+) of user", ln)]
        self.sid = (max(sids) if sids else rng.randint(180, 420)) + 1
        recs: list = []
        for ln in tails[A]:
            m = re.search(r"sshd\[(\d+)\]: Accepted \w+ for (\S+) from (\S+) port (\d+)", ln)
            if m:
                recs.append({"pid": int(m.group(1)), "user": m.group(2), "ip": m.group(3),
                             "port": int(m.group(4)), "sid": None})
                continue
            m = re.search(r"New session (\d+) of user (\S+)\.", ln)
            if m:
                for r in reversed(recs):
                    if r["user"] == m.group(2) and r["sid"] is None:
                        r["sid"] = int(m.group(1))
                        break
                continue
            m = re.search(r"sshd\[(\d+)\]: pam_unix\(sshd:session\): session closed", ln)
            if m:
                recs = [r for r in recs if r["pid"] != int(m.group(1))]
        data = self._load_json("sessions.json")
        loaded = []
        if isinstance(data, dict) and isinstance(data.get("sessions"), list):
            for e in data["sessions"][:3]:
                try:
                    user, tty, ip = e["user"], e["tty"], e["from"]
                    if user not in USERS:
                        continue
                    login = _parse_iso(e["login"])
                    idle = int(e.get("idle_s", 0))
                except (KeyError, TypeError, ValueError):
                    continue
                rec = next((r for r in reversed(recs) if r["user"] == user and r["ip"] == ip), None)
                if rec:
                    recs.remove(rec)
                    pid, port, sid = rec["pid"], rec["port"], rec["sid"] or self._next_sid()
                else:
                    pid, port, sid = self._npid(), rng.randint(32768, 60999), self._next_sid()
                loaded.append({"user": user, "tty": tty, "ip": ip, "pid": pid, "cpid": pid + 1, "spid": pid + 2,
                               "bpid": pid + 11, "sid": sid, "port": port, "login": min(login, now),
                               "last_act": now - timedelta(seconds=max(0, idle))})
        self.sessions = loaded
        for s in loaded:
            self._push_logout(now + timedelta(minutes=rng.uniform(5, 90)), s["sid"])
        if not self.sessions:
            self._login(now, None, rng.uniform(900, 5400))

    def _next_sid(self) -> int:
        self.sid += 1
        return self.sid

    # ------------------------------------------------------------------ processes
    def _init_procs(self, now: datetime) -> None:
        rng = self.rng
        prev = self._load_json("processes.json")
        old = {}
        if isinstance(prev, dict) and isinstance(prev.get("processes"), list):
            for r in prev["processes"]:
                try:
                    mm, ss = str(r["time"]).split(":")
                    old[int(r["pid"])] = (int(mm) * 60 + int(ss), int(r["rss"]))
                except (KeyError, TypeError, ValueError):
                    pass
        el = (now - self.boot).total_seconds()
        rows = [(pid, "root", name, stat, "?", rng.uniform(0.0001, 0.002), 0, 0, 0) for pid, name, stat in _KERNEL]
        for row in rows + _USERLAND:
            pid, user, cmd, stat, tty, avg, rss, vsz, off = row
            avg = avg * rng.uniform(0.85, 1.15)
            cum = avg / 100.0 * max(el - off, 1) * rng.uniform(0.8, 1.2)
            if pid in old:
                cum, rss = float(old[pid][0]), old[pid][1] if rss else 0
            self.procs[pid] = {"pid": pid, "user": user, "cmd": cmd, "stat": stat, "tty": tty, "avg": avg,
                               "rss0": rss, "rss": rss, "vsz": vsz, "start": self.boot + timedelta(seconds=off),
                               "cum": cum}
        self._proc_t = now

    @staticmethod
    def _fmt_start(start: datetime, now: datetime) -> str:
        return f"{start:%H:%M}" if start.date() == now.date() else f"{_MON[start.month - 1]}{start.day:02d}"

    @staticmethod
    def _fmt_time(sec: float) -> str:
        s = int(sec)
        return f"{s // 60}:{s % 60:02d}"

    def _procs_doc(self, now: datetime) -> dict:
        rng = self.rng
        dt = max(0.0, (now - self._proc_t).total_seconds())
        self._proc_t = now
        rows = []
        for p in self.procs.values():
            p["avg"] = max(0.0, p["avg"] * (1 + rng.gauss(0, 0.03)))
            if p["pid"] > 100 or p["avg"] > 0.05:
                p["cum"] += p["avg"] * max(0.0, 1 + rng.gauss(0, 0.4)) * dt / 100.0
            else:
                p["cum"] += p["avg"] * dt / 100.0
            if p["rss0"]:
                p["rss"] = int(min(max(p["rss"] * (1 + rng.gauss(0, 0.002)), p["rss0"] * 0.93), p["rss0"] * 1.07))
            el = max(1.0, (now - p["start"]).total_seconds())
            rows.append(self._row(p["pid"], p["user"], p["cum"] / el * 100, p["rss"], p["vsz"], p["tty"], p["stat"],
                                  p["start"], p["cum"], p["cmd"], now))
        seen = set()
        for s in sorted(self.sessions, key=lambda x: x["login"]):
            u, lg, tty = s["user"], s["login"], s["tty"]
            el = max(1.0, (now - lg).total_seconds())
            j = (s["pid"] * 7919) % 900
            if u not in seen:
                seen.add(u)
                rows.append(self._row(s["spid"], u, 0.0, 9100 + j, 17000, "?", "Ss", lg, el * 0.0004,
                                      "/lib/systemd/systemd --user", now))
                rows.append(self._row(s["spid"] + 1, u, 0.0, 2800 + j // 3, 170640, "?", "S", lg, el * 0.00001,
                                      "(sd-pam)", now))
            rows.append(self._row(s["pid"], "root", 0.0, 9800 + j, 15764, "?", "Ss", lg, el * 0.0002,
                                  f"sshd: {u} [priv]", now))
            rows.append(self._row(s["cpid"], u, 0.0, 7120 + j // 2, 16436, "?", "S", lg, el * 0.0006,
                                  f"sshd: {u}@{tty}", now))
            rows.append(self._row(s["bpid"], u, 0.0, 5460 + j // 4, 12240, tty, "Ss+", lg, el * 0.001,
                                  "-bash", now))
        rows.sort(key=lambda r: r["pid"])
        return {"updated": _iso(now), "boot": _iso(self.boot), "processes": rows}

    def _row(self, pid, user, cpu, rss, vsz, tty, stat, start, cum, cmd, now) -> dict:
        return {"pid": pid, "user": user, "cpu": round(cpu, 1), "mem": round(rss / MEM_KB * 100, 1), "vsz": vsz,
                "rss": rss, "tty": tty, "stat": stat, "start": self._fmt_start(start, now),
                "time": self._fmt_time(cum), "cmd": cmd}

    def _sessions_doc(self, now: datetime) -> dict:
        busy = 0.25 if _weight(now) >= 0.9 else 0.05
        out = []
        for s in sorted(self.sessions, key=lambda x: x["login"]):
            if self.rng.random() < busy:
                s["last_act"] = now - timedelta(seconds=self.rng.randint(0, 3))
            idle = max(0, int((now - s["last_act"]).total_seconds()))
            out.append({"user": s["user"], "tty": s["tty"], "from": s["ip"], "login": _iso(s["login"]),
                        "idle_s": idle})
        return {"updated": _iso(now), "sessions": out}

    # ------------------------------------------------------------------ main loop pieces
    def _bootstrap(self, now: datetime) -> None:
        os.makedirs(self.dir, exist_ok=True)
        self.boot = self._load_boot(now)
        self._init_keys()
        self._init_jobs()
        have = all(os.path.exists(self.p(f)) and os.path.getsize(self.p(f)) > 0 for f in (A, S))
        if have:
            self._resume(now)
        else:
            self._seed(now)
        self._init_procs(now)
        self.last_tick = now.replace(second=0, microsecond=0)
        self.next_event = now + timedelta(seconds=self.rng.uniform(5, 20) / _weight(now))
        self.ready = True

    def step(self, now: datetime | None = None) -> int:
        """One iteration. Returns number of log lines appended. Never raises."""
        if now is None:
            now = _utcnow()
        elif now.tzinfo is not None:
            now = now.astimezone(timezone.utc).replace(tzinfo=None)
        now = now.replace(microsecond=0)
        n = 0
        with _LOCK:
            if self.last_beat is None or (now - self.last_beat).total_seconds() >= HEARTBEAT_S:
                self.last_beat = now
                try:
                    self._beat(now)
                except Exception as exc:  # pragma: no cover
                    self._warn("heartbeat", exc)
            if not self.ready:
                if self._retry_at is not None and now < self._retry_at:
                    return 0
                try:
                    self._bootstrap(now)
                except Exception as exc:
                    self._warn("bootstrap", exc)
                    self._retry_at = now + timedelta(seconds=30)
                    return 0
            try:
                n = self._live(now)
            except Exception as exc:
                self._warn("live", exc)
            for attr, name, gap, builder in (("last_sessions", "sessions.json", SESSIONS_S, self._sessions_doc),
                                             ("last_procs", "processes.json", PROCS_S, self._procs_doc)):
                last = getattr(self, attr)
                if last is None or (now - last).total_seconds() >= gap:
                    setattr(self, attr, now)
                    try:
                        self._atomic(name, json.dumps(builder(now)) + "\n")
                    except Exception as exc:
                        self._warn("build " + name, exc)
        return n

    def _live(self, now: datetime) -> int:
        rng = self.rng
        t = max(self.last_tick, now - timedelta(minutes=10))
        while t + timedelta(minutes=1) <= now:
            t += timedelta(minutes=1)
            for j in self.jobs:
                if self._job_due(j, t):
                    self._run_job(j, min(t, now))
        self.last_tick = now.replace(second=0, microsecond=0)
        self._advance(now)
        if now >= self.next_event:
            self._random_event(now)
            self.next_event = now + timedelta(seconds=rng.uniform(5, 20) / _weight(now))
            self._advance(now)
        return self._flush()


GhostState = GhostWorld


def run() -> None:
    """Blocking loop for a daemon thread. Never raises."""
    world = None
    while True:
        try:
            if world is None:
                world = GhostWorld()
            world.step()
        except Exception as exc:
            print(f"ghost_admin: loop error: {exc}", flush=True)
        time.sleep(1.0)


if __name__ == "__main__":
    run()
