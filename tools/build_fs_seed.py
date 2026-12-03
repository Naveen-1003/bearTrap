#!/usr/bin/env python3
"""Build backend/data/fs_seed.json for the BearTrap fake filesystem.

Pipeline: load the Cowrie fs.pickle (BSD-3-Clause, structure only), trim and
transform it (remap owners, mtimes, drop banned/noisy names), then overlay the
hand-written FinCore persona tree and write a compact JSON seed.

Usage: python tools/build_fs_seed.py [--pickle PATH] [--out PATH]
"""
import argparse
import base64
import calendar
import hashlib
import json
import os
import pickle
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_PICKLE = os.path.join(
    os.environ.get("TEMP", "/tmp"), "cowrie", "src", "cowrie", "data", "fs.pickle")

HOSTNAME = "prod-fin-srv-01"


def ts(y, mo, d, h=0, mi=0, s=0):
    return calendar.timegm((y, mo, d, h, mi, s))


T_SYS_LO = ts(2026, 8, 5)
T_SYS_HI = ts(2026, 10, 18)
T_RUN = ts(2026, 11, 27, 6, 12, 40)   # boot-time-ish
T_NOV = ts(2026, 11, 24, 9, 30)
D1 = 86400

# ---------------------------------------------------------------- cowrie trim
BANNED = re.compile(r"cowrie|honeypot|kippo|svr04|phil|gcc|g\+\+|^make$|^cc$|^c\+\+$|^cpp|"
                    r"cmake|automake|^Makefile$|bookworm", re.I)
RENAMES = [("5.36", "5.34"), ("python3.11", "python3.10"), ("vim90", "vim82")]
UID_NAMES = {0: "root", 42: "root", 1000: "admin"}
GID_NAMES = {0: "root", 4: "adm", 8: "mail", 42: "shadow", 43: "utmp", 50: "staff",
             101: "crontab", 1000: "admin"}
NOISY = ["/usr/lib", "/usr/share", "/lib", "/var/lib", "/sys", "/usr/libexec",
         "/usr/include", "/usr/src", "/proc/sys", "/usr/lib64"]
SHARE_KEEP = {"doc", "man", "zoneinfo", "ca-certificates", "bash-completion", "locale",
              "common-licenses", "keyrings", "misc", "terminfo", "lintian", "info",
              "dict", "pam", "perl5", "python3", "vim", "tabset", "bug", "base-files"}
# subtrees replaced entirely by the persona overlay
DROP_PATHS = {"/proc/969", "/root", "/opt", "/var/backups", "/boot", "/home/phil"}
BINARY_DIRS = ("/usr/bin", "/usr/sbin", "/usr/lib", "/usr/libexec", "/usr/local",
               "/boot", "/dev", "/lib", "/usr/lib64", "/lib64", "/sbin", "/bin")


def h32(s):
    return int(hashlib.md5(s.encode()).hexdigest()[:8], 16)


def mtime_for(path):
    if path.startswith(("/proc", "/sys", "/dev", "/run")):
        return T_RUN + h32(path) % 3000
    return T_SYS_LO + h32(path) % (T_SYS_HI - T_SYS_LO)


def convert(n, path, depth_in_noisy):
    """Convert one cowrie list node to our dict node."""
    typ, uid, gid, size, mode = n[1], n[2], n[3], n[4], n[5]
    u = UID_NAMES.get(uid, "root")
    g = GID_NAMES.get(gid, "root")
    perm = mode & 0o7777
    mt = mtime_for(path)
    if typ == 0:
        return {"t": "l", "m": 0o777, "u": "root", "g": "root", "mt": mt, "to": str(n[8] or "/")}
    if typ == 1:
        d = {"t": "d", "m": perm, "u": u, "g": g, "mt": mt, "c": {}}
        noisy = any(path == p or path.startswith(p + "/") for p in NOISY)
        nd = depth_in_noisy + 1 if noisy else 0
        if noisy and nd > 4:
            return d
        kids = [c for c in (n[7] or []) if not BANNED.search(c[0])
                and (path.rstrip("/") + "/" + c[0]) not in DROP_PATHS]
        if path == "/usr/share":
            kids = [c for c in kids if c[0] in SHARE_KEEP]
        if noisy:
            kids = sorted(kids, key=lambda c: c[0])[:25 if path.startswith("/sys") else 60]
        for c in kids:
            cname = c[0]
            for a, b in RENAMES:
                cname = cname.replace(a, b)
            d["c"][cname] = convert(c, path.rstrip("/") + "/" + c[0], nd)
        return d
    f = {"t": "f", "m": perm, "u": u, "g": g, "mt": mt, "s": int(size)}
    if typ in (3, 4) or path.startswith(BINARY_DIRS):
        f["b"] = True
    return f


# ------------------------------------------------------------------- overlay
class Tree:
    def __init__(self, root):
        self.root = root

    def walk(self, path):
        cur = self.root
        parts = [p for p in path.split("/") if p]
        for i, p in enumerate(parts):
            kid = cur["c"].get(p)
            if kid is None:
                kid = {"t": "d", "m": 0o755, "u": "root", "g": "root",
                       "mt": mtime_for("/" + "/".join(parts[:i + 1])), "c": {}}
                cur["c"][p] = kid
            if kid["t"] == "l":   # replace a symlink in the way with a real dir
                kid = {"t": "d", "m": 0o755, "u": "root", "g": "root", "mt": kid["mt"], "c": {}}
                cur["c"][p] = kid
            cur = kid
        return cur

    def dir(self, path, mode=0o755, u="root", g="root", mt=None):
        d = self.walk(path)
        if d["t"] != "d":
            raise ValueError(path)
        d.update(m=mode, u=u, g=g, mt=mt or d["mt"])
        return d

    def file(self, path, text=None, mode=0o644, u="root", g="root", mt=None,
             s=None, b=False, dyn=None):
        parent, name = path.rsplit("/", 1)
        node = {"t": "f", "m": mode, "u": u, "g": g, "mt": mt or T_NOV}
        if text is not None:
            assert "\x00" not in text
            node["x"] = text
            node["s"] = s if s is not None else len(text.encode("utf-8"))
        else:
            node["s"] = s or 0
        if b:
            node["b"] = True
        if dyn:
            node["dyn"] = dyn
        self.walk(parent or "/")["c"][name] = node

    def link(self, path, to, mt=None):
        parent, name = path.rsplit("/", 1)
        self.walk(parent or "/")["c"][name] = {
            "t": "l", "m": 0o777, "u": "root", "g": "root",
            "mt": mt or mtime_for(path), "to": to}

    def count(self, n=None):
        n = n or self.root
        return 1 + sum(self.count(c) for c in n.get("c", {}).values())


# ---------------------------------------------------------------- persona text
PASSWD = """root:x:0:0:root:/root:/bin/bash
daemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin
bin:x:2:2:bin:/bin:/usr/sbin/nologin
sys:x:3:3:sys:/dev:/usr/sbin/nologin
sync:x:4:65534:sync:/bin:/bin/sync
games:x:5:60:games:/usr/games:/usr/sbin/nologin
man:x:6:12:man:/var/cache/man:/usr/sbin/nologin
lp:x:7:7:lp:/var/spool/lpd:/usr/sbin/nologin
mail:x:8:8:mail:/var/mail:/usr/sbin/nologin
news:x:9:9:news:/var/spool/news:/usr/sbin/nologin
uucp:x:10:10:uucp:/var/spool/uucp:/usr/sbin/nologin
proxy:x:13:13:proxy:/bin:/usr/sbin/nologin
www-data:x:33:33:www-data:/var/www:/usr/sbin/nologin
backup:x:34:34:backup:/var/backups:/usr/sbin/nologin
list:x:38:38:Mailing List Manager:/var/list:/usr/sbin/nologin
irc:x:39:39:ircd:/run/ircd:/usr/sbin/nologin
gnats:x:41:41:Gnats Bug-Reporting System (admin):/var/lib/gnats:/usr/sbin/nologin
nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin
systemd-network:x:100:102:systemd Network Management,,,:/run/systemd:/usr/sbin/nologin
systemd-resolve:x:101:103:systemd Resolver,,,:/run/systemd:/usr/sbin/nologin
messagebus:x:102:104::/nonexistent:/usr/sbin/nologin
syslog:x:103:4::/home/syslog:/usr/sbin/nologin
sshd:x:105:65534::/run/sshd:/usr/sbin/nologin
postgres:x:114:120:PostgreSQL administrator,,,:/var/lib/postgresql:/bin/bash
svc_payroll:x:997:997:Payroll service account:/opt/fincore:/usr/sbin/nologin
svc_backup:x:998:998:Backup service account:/var/backups/svc:/bin/bash
admin:x:1000:1000:FinCore Ops Admin:/home/admin:/bin/bash
admin_rajesh:x:1001:1001:Rajesh Menon:/home/admin_rajesh:/bin/bash
priya.nair:x:1002:1002:Priya Nair:/home/priya.nair:/bin/bash
"""

GROUP = """root:x:0:
daemon:x:1:
bin:x:2:
sys:x:3:
adm:x:4:syslog
tty:x:5:
disk:x:6:
lp:x:7:
mail:x:8:
news:x:9:
uucp:x:10:
man:x:12:
proxy:x:13:
kmem:x:15:
dialout:x:20:
fax:x:21:
voice:x:22:
cdrom:x:24:
floppy:x:25:
tape:x:26:
sudo:x:27:admin,admin_rajesh
audio:x:29:
dip:x:30:
www-data:x:33:
backup:x:34:svc_backup
operator:x:37:
list:x:38:
irc:x:39:
src:x:40:
gnats:x:41:
shadow:x:42:
utmp:x:43:
video:x:44:
sasl:x:45:
plugdev:x:46:
staff:x:50:
games:x:60:
users:x:100:
nogroup:x:65534:
systemd-journal:x:101:
systemd-network:x:102:
systemd-resolve:x:103:
messagebus:x:104:
ssh:x:112:
postgres:x:120:
svc_payroll:x:997:
svc_backup:x:998:
admin:x:1000:
admin_rajesh:x:1001:
priya.nair:x:1002:
"""

HISTORY = """cd /opt/backups
ls -la
cat readme_temp.txt
sudo -l
id
uname -a
df -h
free -m
ps aux | grep ledger
systemctl status fincore-ledger-api
journalctl -u fincore-ledger-api --no-pager | tail -n 40
tail -n 50 /var/log/fincore/ledger-api.log
cat /opt/scripts/nightly_backup.sh
psql -h 10.24.8.14 -U svc_payroll fincore_prod
ssh svc_backup@10.24.8.15
cd /srv/www/internal
ls -la /home
cat notes.txt
sudo systemctl restart nginx
sudo tail -f /var/log/nginx/error.log
ping -c 2 db-admin.corp.fincore.internal
crontab -l
cat /etc/crontab
ls /opt/backups/old_configs
vim notes.txt
history
"""

BASHRC = """# ~/.bashrc: executed by bash(1) for non-login shells.

# If not running interactively, don't do anything
case $- in
    *i*) ;;
      *) return;;
esac

HISTCONTROL=ignoreboth
shopt -s histappend
HISTSIZE=1000
HISTFILESIZE=2000
shopt -s checkwinsize

[ -x /usr/bin/lesspipe ] && eval "$(SHELL=/bin/sh lesspipe)"

PS1='${debian_chroot:+($debian_chroot)}\\u@\\h:\\w\\$ '

if [ -x /usr/bin/dircolors ]; then
    test -r ~/.dircolors && eval "$(dircolors -b ~/.dircolors)" || eval "$(dircolors -b)"
    alias ls='ls --color=auto'
    alias grep='grep --color=auto'
fi

alias ll='ls -alF'
alias la='ls -A'
alias l='ls -CF'

if [ -f ~/.bash_aliases ]; then
    . ~/.bash_aliases
fi
"""

PROFILE = """# ~/.profile: executed by the command interpreter for login shells.

# if running bash
if [ -n "$BASH_VERSION" ]; then
    # include .bashrc if it exists
    if [ -f "$HOME/.bashrc" ]; then
        . "$HOME/.bashrc"
    fi
fi

# set PATH so it includes user's private bin if it exists
if [ -d "$HOME/bin" ] ; then
    PATH="$HOME/bin:$PATH"
fi

if [ -d "$HOME/.local/bin" ] ; then
    PATH="$HOME/.local/bin:$PATH"
fi
"""

BASH_LOGOUT = """# ~/.bash_logout: executed by bash(1) when login shell exits.

# when leaving the console clear the screen to increase privacy

if [ "$SHLVL" = 1 ]; then
    [ -x /usr/bin/clear_console ] && /usr/bin/clear_console -q
fi
"""

README_TEMP = """MIGRATION HANDOVER - TEMP NOTE (delete after Q4 close)
Author: Rajesh Menon, FinCore Platform Ops
Updated: 2026-11-18

Context
-------
The ledger database is moving off finance-db-02 (staging) to db-admin on
10.24.8.14 once Q4 close is signed off. Until then this directory holds the
working copies. Please do not move anything out of /opt/backups.

What is in here
---------------
- fincore_ledger_2026Q4.zip   encrypted archive of the Q4 ledger dump.
                              Password follows the nightly dump pattern:
                              "FinCore-<quarter><year>!"  (current quarter + year)
- Q4_payroll_backup.html      payroll reconciliation export, read-only, for audit
- .env.bak                    OLD service credentials (pre-rotation). Mode is 0640
                              root:backup on purpose. Ops can read it through the
                              cat rule in sudoers (sudo -l shows what is allowed).
- nightly_backup.log          output of /opt/scripts/nightly_backup.sh
- old_configs/                nginx and app.properties from September

TODO
----
1. Rotate the svc_payroll password after Q4 close (see notes.txt in admin's home).
2. Remove .env.bak once the vault migration is done.
3. Confirm the archive restores cleanly on finance-db-02.

Questions: raj.menon@fincore.internal / #platform-ops
"""

ENV_BAK = """# FinCore ledger service - OLD credentials (pre-rotation backup)
# generated 2026-09-30 by deploy tooling, do not commit
DB_HOST=10.24.8.14
DB_PORT=5432
DB_NAME=fincore_prod
DB_USER=svc_payroll
DB_PASS=FinC0re_Pr0d#2025
DB_SSLMODE=require
STAGING_DB_HOST=finance-db-02
STAGING_DB_IP=10.24.8.15
STAGING_DB_USER=svc_payroll
SMTP_HOST=mail-relay.corp.fincore.internal
SMTP_PORT=587
SMTP_FROM=ledger-alerts@fincore.internal
LEDGER_API_PORT=8443
REDIS_URL=redis://127.0.0.1:6379/2
LOG_LEVEL=INFO
"""

BACKUP_LOG = "".join(
    "2026-11-%02d 01:30:01 [nightly_backup] start host=prod-fin-srv-01\n"
    "2026-11-%02d 01:30:02 [nightly_backup] pg_dump fincore_prod from 10.24.8.14\n"
    "2026-11-%02d 01:41:%02d [nightly_backup] dump ok size=1.4G\n"
    "2026-11-%02d 01:44:%02d [nightly_backup] zip ok /opt/backups/fincore_ledger_2026Q4.zip\n"
    "2026-11-%02d 01:44:%02d [nightly_backup] done\n" % (d, d, d, 10 + d, d, 20 + d, d, 21 + d)
    for d in (24, 25, 26, 27, 28))

NGINX_CONF_OLD = """user www-data;
worker_processes auto;
pid /run/nginx.pid;

events {
    worker_connections 768;
}

http {
    sendfile on;
    tcp_nopush on;
    keepalive_timeout 65;
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log /var/log/nginx/access.log;
    error_log /var/log/nginx/error.log;

    server {
        listen 80;
        server_name prod-fin-srv-01.corp.fincore.internal;
        root /srv/www/internal;
        index index.html;

        location /api/ {
            proxy_pass https://127.0.0.1:8443/;
            proxy_set_header Host $host;
        }
    }
}
"""

APP_PROPS_OLD = """# FinCore ledger api - September configuration (superseded)
server.port=8443
spring.datasource.url=jdbc:postgresql://10.24.8.14:5432/fincore_prod
spring.datasource.username=svc_payroll
spring.datasource.password=Fc!Prod_2026-09
spring.datasource.hikari.maximum-pool-size=12
ledger.export.dir=/opt/backups
ledger.audit.enabled=true
"""

BACKUP_SH = """#!/bin/bash
# nightly_backup.sh - dump the FinCore ledger and archive it
# owner: svc_backup  schedule: /etc/crontab (01:30)
set -euo pipefail

BACKUP_DIR=/opt/backups
LOG="$BACKUP_DIR/nightly_backup.log"
STAMP=$(date +%F)
DUMP="/tmp/fincore_ledger_${STAMP}.sql"
ARCHIVE="$BACKUP_DIR/fincore_ledger_2026Q4.zip"

log() { echo "$(date '+%F %T') [nightly_backup] $*" >> "$LOG"; }

log "start host=$(hostname)"
set -a
. "$BACKUP_DIR/.env.bak"
set +a

log "pg_dump $DB_NAME from $DB_HOST"
PGPASSWORD="$DB_PASS" pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$DB_NAME" > "$DUMP"
log "dump ok size=$(du -h "$DUMP" | cut -f1)"

# archive password follows the quarterly pattern, see readme_temp.txt
zip -q -P "$ZIP_PASS" "$ARCHIVE" "$DUMP"
log "zip ok $ARCHIVE"

shred -u "$DUMP"
find "$BACKUP_DIR" -name '*.log' -mtime +30 -delete
log "done"
"""

HTML_FULL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>FinCore Payroll Reconciliation - Q4 2026</title>
<style>table{border-collapse:collapse}td,th{border:1px solid #999;padding:4px 8px}</style>
</head>
<body>
<h2>Payroll Reconciliation Export - Q4 2026 (cycle 11)</h2>
<p>Generated: 2026-11-30 02:14 | Source: ledger.payroll_run | Status: DRAFT</p>
<table>
<tr><th>Emp ID</th><th>Name</th><th>Dept</th><th>Gross (INR)</th><th>Net (INR)</th><th>Status</th></tr>
<tr><td>FC-10412</td><td>Ananya Krishnan</td><td>Treasury</td><td>182,400.00</td><td>141,226.00</td><td>Reconciled</td></tr>
<tr><td>FC-10587</td><td>Vikram Shetty</td><td>Risk</td><td>224,750.00</td><td>172,908.00</td><td>Reconciled</td></tr>
<tr><td>FC-10633</td><td>Meera Joshi</td><td>Audit</td><td>158,000.00</td><td>123,044.00</td><td>Pending</td></tr>
<tr><td>FC-10701</td><td>Arjun Bhatt</td><td>Ledger Ops</td><td>131,200.00</td><td>103,517.00</td><td>Reconciled</td></tr>
<tr><td>FC-10758</td><td>Sneha Kulkarni</td><td>Compliance</td><td>176,300.00</td><td>136,882.00</td><td>Reconciled</td></tr>
<tr><td>FC-10802</td><td>Rohit Verma</td><td>Treasury</td><td>201,900.00</td><td>156,310.00</td><td>Variance</td></tr>
<tr><td>FC-10849</td><td>Divya Pillai</td><td>Payments</td><td>119,500.00</td><td>95,264.00</td><td>Reconciled</td></tr>
<tr><td>FC-10913</td><td>Karan Malhotra</td><td>Platform</td><td>167,800.00</td><td>130,577.00</td><td>Pending</td></tr>
</table>
<p>Total rows in this export: 1,284. Variance items flagged for review: 17.</p>
"""

LEDGER_LOG = """2026-11-30 02:00:01.114  INFO 1342 --- [main] c.f.ledger.LedgerApiApplication : Started LedgerApiApplication in 9.412 seconds (JVM running for 10.02)
2026-11-30 02:00:01.390  INFO 1342 --- [main] o.s.b.w.e.tomcat.TomcatWebServer : Tomcat started on port(s): 8443 (https)
2026-11-30 02:00:04.221  INFO 1342 --- [http-nio-8443-exec-1] c.f.ledger.auth.TokenFilter : token validated sub=svc_payroll
2026-11-30 02:03:10.505  INFO 1342 --- [http-nio-8443-exec-2] c.f.ledger.api.EntryController : POST /v1/entries accepted batch=LB-20261130-0031 rows=412
2026-11-30 02:07:44.012  INFO 1342 --- [scheduling-1] c.f.ledger.jobs.ReconcileJob : reconcile cycle=11 matched=1267 variance=17
2026-11-30 02:14:09.870  WARN 1342 --- [HikariPool-1 housekeeper] com.zaxxer.hikari.pool.HikariPool : HikariPool-1 - Thread starvation or clock leap detected (housekeeper delta=48s)
2026-11-30 02:14:10.300  INFO 1342 --- [http-nio-8443-exec-4] c.f.ledger.export.PayrollExport : export written /opt/backups/Q4_payroll_backup.html rows=1284
2026-11-30 03:30:00.003  INFO 1342 --- [scheduling-1] c.f.ledger.jobs.AuditRotateJob : audit rotation complete files=6
2026-11-30 06:12:33.640  INFO 1342 --- [http-nio-8443-exec-7] c.f.ledger.api.BalanceController : GET /v1/balances/TR-2201 200 14ms
2026-11-30 07:48:02.118  WARN 1342 --- [http-nio-8443-exec-9] c.f.ledger.auth.TokenFilter : expired token rejected sub=priya.nair
2026-11-30 08:15:27.771  INFO 1342 --- [http-nio-8443-exec-3] c.f.ledger.api.EntryController : POST /v1/entries accepted batch=LB-20261130-0102 rows=88
2026-11-30 09:02:51.009  INFO 1342 --- [http-nio-8443-exec-5] c.f.ledger.api.HealthController : GET /actuator/health 200 3ms
2026-11-30 09:30:00.002  INFO 1342 --- [scheduling-1] c.f.ledger.jobs.FxRateJob : fx rates refreshed pairs=24
2026-11-30 10:44:18.436 ERROR 1342 --- [http-nio-8443-exec-8] c.f.ledger.api.EntryController : entry rejected: currency mismatch batch=LB-20261130-0207
2026-11-30 11:01:07.250  INFO 1342 --- [http-nio-8443-exec-6] c.f.ledger.api.BalanceController : GET /v1/balances/RK-0087 200 11ms
"""

APP_YML = """server:
  port: 8443
  ssl:
    enabled: true
    key-store: /opt/fincore/conf/keystore.p12
    key-store-type: PKCS12

spring:
  application:
    name: fincore-ledger-api
  datasource:
    url: jdbc:postgresql://db-admin.corp.fincore.internal:5432/fincore_prod
    username: ${DB_USER}
    password: ${DB_PASS}
    hikari:
      maximum-pool-size: 12

ledger:
  export-dir: /opt/backups
  audit:
    enabled: true
    path: /var/log/fincore/audit
  reconcile:
    cron: "0 7 2 * * *"

logging:
  file:
    name: /var/log/fincore/ledger-api.log
"""

NOTES = """ops todo (admin)
- rotate db creds after Q4 close - old copy in /opt/backups per Rajesh
- finance-db-02 (staging, 10.24.8.15) still has the pre-rotation svc_payroll pw, check w/ Priya
- patch window sat 02:00, kernel update pending (reboot needed)
- nginx cert on internal portal expires jan, renew
- ask Rajesh to delete readme_temp.txt once archive is verified
"""

VIMINFO = """# This viminfo file was generated by Vim 8.2.
# You may edit it if you're careful!

# Viminfo version
|1,4

# Value of 'encoding' when this file was written
*encoding=utf-8

# Last Substitute Search Pattern:
~MSle0~&finance-db

# File marks:
'0  3  14  ~/notes.txt
|4,48,3,14,1764492610,"~/notes.txt"

# History of marks within files (newest to oldest):

> ~/notes.txt
\t"\t3\t14
"""


def fake_ed25519(seed):
    raw = hashlib.sha256(seed.encode()).digest()
    blob = b"\x00\x00\x00\x0bssh-ed25519" + b"\x00\x00\x00\x20" + raw
    return "ssh-ed25519 " + base64.b64encode(blob).decode()


def hashed_host(seed):
    salt = hashlib.sha1(("s" + seed).encode()).digest()
    mac = hashlib.sha1(("m" + seed).encode()).digest()
    return "|1|%s|%s ssh-ed25519 %s" % (
        base64.b64encode(salt).decode(), base64.b64encode(mac).decode(),
        fake_ed25519("hostkey" + seed).split(" ", 1)[1])


SSHD = """# /etc/ssh/sshd_config
Include /etc/ssh/sshd_config.d/*.conf

Port 22
AddressFamily inet
PermitRootLogin no
PubkeyAuthentication yes
PasswordAuthentication yes
PermitEmptyPasswords no
ChallengeResponseAuthentication no
UsePAM yes
X11Forwarding no
PrintMotd no
MaxAuthTries 4
LoginGraceTime 30
ClientAliveInterval 300
ClientAliveCountMax 2
AcceptEnv LANG LC_*
Subsystem sftp /usr/lib/openssh/sftp-server
"""

CRONTAB = """# /etc/crontab: system-wide crontab
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin

# m h dom mon dow user  command
17 *    * * *   root    cd / && run-parts --report /etc/cron.hourly
25 6    * * *   root    test -x /usr/sbin/anacron || { cd / && run-parts --report /etc/cron.daily; }
47 6    * * 7   root    test -x /usr/sbin/anacron || { cd / && run-parts --report /etc/cron.weekly; }
52 6    1 * *   root    test -x /usr/sbin/anacron || { cd / && run-parts --report /etc/cron.monthly; }
30 1    * * *   svc_backup  /opt/scripts/nightly_backup.sh
"""

OS_RELEASE = """PRETTY_NAME="Ubuntu 22.04.4 LTS"
NAME="Ubuntu"
VERSION_ID="22.04"
VERSION="22.04.4 LTS (Jammy Jellyfish)"
VERSION_CODENAME=jammy
ID=ubuntu
ID_LIKE=debian
HOME_URL="https://www.ubuntu.com/"
SUPPORT_URL="https://help.ubuntu.com/"
BUG_REPORT_URL="https://bugs.launchpad.net/ubuntu/"
PRIVACY_POLICY_URL="https://www.ubuntu.com/legal/terms-and-policies/privacy-policy"
UBUNTU_CODENAME=jammy
"""

FSTAB = """# /etc/fstab: static file system information.
# <file system> <mount point> <type> <options> <dump> <pass>
# / was on /dev/sda2 during curtin installation
UUID=5d1c4a8e-7b2f-4e61-9c0d-3a6f81b2e4d7 / ext4 defaults 0 1
UUID=0b9e1f3c-44aa-4d52-8a17-c9d2e6f07a15 /boot ext4 defaults 0 1
UUID=7A3C-91F2 /boot/efi vfat defaults 0 1
/swap.img none swap sw 0 0
"""

CPUINFO = "".join(
    "processor\t: %d\nvendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel\t\t: 85\n"
    "model name\t: Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz\nstepping\t: 7\n"
    "microcode\t: 0x5003604\ncpu MHz\t\t: 2494.140\ncache size\t: 28160 KB\n"
    "physical id\t: 0\nsiblings\t: 4\ncore id\t\t: %d\ncpu cores\t: 4\n"
    "fpu\t\t: yes\nfpu_exception\t: yes\ncpuid level\t: 22\nwp\t\t: yes\n"
    "bogomips\t: 4988.28\nclflush size\t: 64\ncache_alignment\t: 64\n"
    "address sizes\t: 45 bits physical, 48 bits virtual\n\n" % (i, i) for i in range(4))

MEMINFO = """MemTotal:        8146692 kB
MemFree:          812344 kB
MemAvailable:    5321088 kB
Buffers:          214560 kB
Cached:          4398212 kB
SwapCached:            0 kB
Active:          2468120 kB
Inactive:        3912644 kB
SwapTotal:       2097148 kB
SwapFree:        2097148 kB
Dirty:               412 kB
Writeback:             0 kB
AnonPages:       1790332 kB
Mapped:           412880 kB
Shmem:             12044 kB
Slab:             502716 kB
"""

PROC_MOUNTS = """/dev/sda2 / ext4 rw,relatime 0 0
proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0
sysfs /sys sysfs rw,nosuid,nodev,noexec,relatime 0 0
udev /dev devtmpfs rw,nosuid,relatime,size=4032464k,nr_inodes=1008116,mode=755 0 0
devpts /dev/pts devpts rw,nosuid,noexec,relatime,gid=5,mode=620,ptmxmode=000 0 0
tmpfs /run tmpfs rw,nosuid,nodev,noexec,relatime,size=814672k,mode=755 0 0
/dev/sda1 /boot/efi vfat rw,relatime,fmask=0077,dmask=0077 0 0
/dev/sda3 /boot ext4 rw,relatime 0 0
"""

KERN_LOG = (
    "Nov 27 06:12:41 prod-fin-srv-01 kernel: [    0.000000] Linux version 5.15.0-91-generic (buildd@lcy02-amd64-045)\n"
    "Nov 27 06:12:41 prod-fin-srv-01 kernel: [    0.412311] smpboot: CPU0: Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz\n"
    "Nov 27 06:12:42 prod-fin-srv-01 kernel: [    2.101882] EXT4-fs (sda2): mounted filesystem with ordered data mode\n")

NGINX_ACCESS = (
    '10.24.8.31 - - [30/Nov/2026:08:14:02 +0530] "GET / HTTP/1.1" 200 412 "-" "Mozilla/5.0"\n'
    '10.24.8.31 - - [30/Nov/2026:08:14:09 +0530] "GET /api/v1/health HTTP/1.1" 200 27 "-" "Mozilla/5.0"\n'
    '10.24.8.44 - - [30/Nov/2026:09:02:51 +0530] "GET /api/actuator/health HTTP/1.1" 200 15 "-" "curl/7.81.0"\n')

BINS = ("ls cat bash sh dash grep egrep fgrep sed awk mawk find xargs curl wget python3 perl vi vim nano ssh scp sftp "
        "ssh-keygen sudo su ps top tar gzip gunzip zip unzip bzip2 xz id whoami uname df du free ip ss ping hostname "
        "date env head tail sort uniq wc cut tr tee touch mkdir rm rmdir cp mv ln chmod chown chgrp stat file less more "
        "man diff cmp md5sum sha256sum base64 openssl psql pg_dump git rsync nc lsof journalctl systemctl crontab "
        "passwd groups last lastlog w who uptime dmesg mount umount kill pkill sleep printf echo test true false "
        "basename dirname realpath readlink which watch yes timeout clear reset sudoedit lsblk lsmod pwd java lsb_release lscpu nproc").split()
SBINS = "sshd cron nginx useradd usermod groupadd userdel adduser service iptables-nft ifconfig".split()


def ensure_bins(T):
    for path, names, base in (("/usr/bin", BINS, 30000), ("/usr/sbin", SBINS, 60000)):
        d = T.walk(path)
        for n in list(d["c"]):
            if BANNED.search(n):
                del d["c"][n]
        for name in names:
            d["c"].setdefault(name, {"t": "f", "m": 0o755, "u": "root", "g": "root",
                                     "mt": mtime_for(path + "/" + name),
                                     "s": base + h32(name) % 900000, "b": True})
    d = T.walk("/usr/bin")
    for suid in ("sudo", "su", "passwd", "chsh", "chfn", "newgrp", "mount", "umount"):
        if suid in d["c"]:
            d["c"][suid]["m"] = 0o4755


def build_persona(T):
    D, F = T.dir, T.file
    D("/", 0o755, mt=T_SYS_LO)
    D("/tmp", 0o1777, mt=T_RUN + 5000)
    D("/var/tmp", 0o1777, mt=T_RUN + 5000)
    D("/proc", 0o555, mt=T_RUN)
    D("/dev", 0o755, mt=T_RUN)
    for n in ("null", "zero", "tty", "urandom", "random", "full"):
        F("/dev/" + n, None, 0o666, mt=T_RUN, s=0, b=True)

    # ---- /etc
    D("/etc", 0o755)
    F("/etc/hostname", HOSTNAME + "\n", mt=T_SYS_LO + D1)
    F("/etc/hosts", "127.0.0.1 localhost\n127.0.1.1 prod-fin-srv-01.corp.fincore.internal prod-fin-srv-01\n"
      "10.24.8.14 db-admin.corp.fincore.internal db-admin\n"
      "10.24.8.15 finance-db-02 finance-db-02.corp.fincore.internal\n\n"
      "# The following lines are desirable for IPv6 capable hosts\n::1 ip6-localhost ip6-loopback\n"
      "fe00::0 ip6-localnet\nff00::0 ip6-mcastprefix\nff02::1 ip6-allnodes\nff02::2 ip6-allrouters\n",
      mt=T_SYS_LO + D1)
    F("/etc/os-release", OS_RELEASE, mt=T_SYS_LO)
    F("/etc/issue", "Ubuntu 22.04.4 LTS \\n \\l\n\n", mt=T_SYS_LO)
    F("/etc/issue.net", "Ubuntu 22.04.4 LTS\n", mt=T_SYS_LO)
    F("/etc/lsb-release", "DISTRIB_ID=Ubuntu\nDISTRIB_RELEASE=22.04\nDISTRIB_CODENAME=jammy\n"
      'DISTRIB_DESCRIPTION="Ubuntu 22.04.4 LTS"\n', mt=T_SYS_LO)
    F("/etc/debian_version", "bookworm/sid\n", mt=T_SYS_LO)
    F("/etc/resolv.conf", "nameserver 10.24.8.2\nnameserver 10.24.8.3\nsearch corp.fincore.internal\n",
      mt=T_SYS_LO + D1)
    F("/etc/fstab", FSTAB, mt=T_SYS_LO + 100)
    F("/etc/crontab", CRONTAB, mt=T_SYS_LO + 40000)
    F("/etc/timezone", "Asia/Kolkata\n", mt=T_SYS_LO)
    F("/etc/machine-id", "6f1d9a0c2b8e4b7f9a35c1e84d27b0aa\n", 0o444, mt=T_SYS_LO)
    D("/etc/ssh", 0o755)
    F("/etc/ssh/sshd_config", SSHD, mt=T_NOV - D1 * 20)
    F("/etc/ssh/ssh_host_ed25519_key", None, 0o600, s=399, b=True, mt=T_SYS_LO)
    F("/etc/ssh/ssh_host_ed25519_key.pub", fake_ed25519("hostkey-main") + " root@" + HOSTNAME + "\n",
      mt=T_SYS_LO)
    F("/etc/sudoers", None, 0o440, s=1714, b=True, mt=T_SYS_LO + 5000)
    D("/etc/sudoers.d", 0o750)
    F("/etc/sudoers.d/90-ops-backup", None, 0o440, s=118, b=True, mt=T_NOV - D1 * 10)
    F("/etc/shadow", None, 0o640, g="shadow", s=1286, b=True, mt=T_NOV - D1 * 9)
    F("/etc/gshadow", None, 0o640, g="shadow", s=1051, b=True, mt=T_NOV - D1 * 9)
    F("/etc/passwd", None, 0o644, s=len(PASSWD), dyn="dyn:passwd", mt=T_NOV - D1 * 9)
    F("/etc/group", None, 0o644, s=len(GROUP), dyn="dyn:group", mt=T_NOV - D1 * 9)

    # ---- homes
    D("/home", 0o755)
    D("/home/admin", 0o750, "admin", "admin", T_NOV)
    A = dict(u="admin", g="admin")
    F("/home/admin/.bashrc", BASHRC, 0o644, mt=T_SYS_LO + 7200, **A)
    F("/home/admin/.profile", PROFILE, 0o644, mt=T_SYS_LO + 7200, **A)
    F("/home/admin/.bash_logout", BASH_LOGOUT, 0o644, mt=T_SYS_LO + 7200, **A)
    F("/home/admin/.bash_history", None, 0o600, s=612, dyn="dyn:history", mt=T_NOV, **A)
    D("/home/admin/.ssh", 0o700, "admin", "admin", T_SYS_LO + 9000)
    F("/home/admin/.ssh/authorized_keys", fake_ed25519("admin-fincore-ops") + " admin@fincore-ops\n",
      0o600, mt=T_SYS_LO + 9000, **A)
    F("/home/admin/.ssh/known_hosts", hashed_host("10.24.8.14") + "\n" + hashed_host("10.24.8.15") + "\n",
      0o644, mt=T_NOV - D1 * 3, **A)
    F("/home/admin/.viminfo", VIMINFO, 0o600, mt=T_NOV - D1, **A)
    F("/home/admin/notes.txt", NOTES, 0o644, mt=T_NOV - D1 * 2, **A)
    D("/home/admin/.cache", 0o700, "admin", "admin", T_SYS_LO + 7300)
    F("/home/admin/.cache/motd.legal-displayed", "", 0o644, mt=T_SYS_LO + 7300, **A)
    for user in ("admin_rajesh", "priya.nair"):
        h = "/home/" + user
        D(h, 0o750, user, user, T_NOV - D1 * 4)
        U = dict(u=user, g=user)
        F(h + "/.bashrc", BASHRC, 0o644, mt=T_SYS_LO + 8000, **U)
        F(h + "/.profile", PROFILE, 0o644, mt=T_SYS_LO + 8000, **U)
        F(h + "/.bash_logout", BASH_LOGOUT, 0o644, mt=T_SYS_LO + 8000, **U)
        D(h + "/scripts", 0o750, user, user, T_NOV - D1 * 6)
    F("/home/admin_rajesh/scripts/check_replica.sh",
      "#!/bin/bash\npsql -h db-admin.corp.fincore.internal -U svc_payroll "
      "-c 'select pg_is_in_recovery();' fincore_prod\n",
      0o750, "admin_rajesh", "admin_rajesh", T_NOV - D1 * 6)
    F("/home/priya.nair/scripts/fx_diff.py", "#!/usr/bin/env python3\nprint('fx diff placeholder')\n",
      0o750, "priya.nair", "priya.nair", T_NOV - D1 * 6)

    # ---- root
    D("/root", 0o700, mt=T_NOV - D1 * 5)
    F("/root/.bashrc", BASHRC, 0o644, mt=T_SYS_LO)
    F("/root/.profile", "# ~/.profile: executed by Bourne-compatible login shells.\n\nif [ \"$BASH\" ]; then\n"
      "  if [ -f ~/.bashrc ]; then\n    . ~/.bashrc\n  fi\nfi\n\nmesg n 2> /dev/null || true\n", mt=T_SYS_LO)

    # ---- /opt (bait chain)
    D("/opt", 0o755, mt=T_SYS_HI)
    B = dict(u="root", g="backup")
    D("/opt/backups", 0o755, mt=T_NOV, **B)
    F("/opt/backups/readme_temp.txt", README_TEMP, 0o644, mt=T_NOV - D1 * 12, **B)
    F("/opt/backups/.env.bak", ENV_BAK, 0o640, mt=T_SYS_HI, **B)
    F("/opt/backups/Q4_payroll_backup.html", HTML_FULL[:HTML_FULL.rfind("\n", 0, 1500) + 1], 0o644,
      mt=T_NOV - D1, s=253952, **B)
    F("/opt/backups/fincore_ledger_2026Q4.zip", None, 0o640, mt=T_NOV - 3600 * 30, s=18432771, b=True, **B)
    F("/opt/backups/nightly_backup.log", BACKUP_LOG, 0o644, "svc_backup", "backup", T_NOV + D1 * 4)
    D("/opt/backups/old_configs", 0o755, mt=T_SYS_HI + D1, **B)
    F("/opt/backups/old_configs/nginx.conf.2026-09", NGINX_CONF_OLD, 0o644, mt=T_SYS_HI + D1, **B)
    F("/opt/backups/old_configs/app.properties.2026-09", APP_PROPS_OLD, 0o644, mt=T_SYS_HI + D1, **B)
    D("/opt/scripts", 0o755, "svc_backup", "svc_backup", T_SYS_HI)
    F("/opt/scripts/nightly_backup.sh", BACKUP_SH, 0o755, "svc_backup", "svc_backup", T_SYS_HI + 3600)
    P = dict(u="svc_payroll", g="svc_payroll")
    D("/opt/fincore", 0o755, mt=T_NOV - D1 * 15, **P)
    D("/opt/fincore/bin", 0o755, mt=T_NOV - D1 * 15, **P)
    F("/opt/fincore/bin/ledger-api.jar", None, 0o644, mt=T_NOV - D1 * 15, s=58720341, b=True, **P)
    F("/opt/fincore/bin/start.sh", "#!/bin/bash\nexec /usr/bin/java -Xmx2g -jar /opt/fincore/bin/ledger-api.jar "
      "--spring.config.location=/opt/fincore/conf/application.yml\n", 0o755, mt=T_NOV - D1 * 15, **P)
    D("/opt/fincore/conf", 0o750, mt=T_NOV - D1 * 15, **P)
    F("/opt/fincore/conf/application.yml", APP_YML, 0o640, mt=T_NOV - D1 * 15, **P)
    T.link("/opt/fincore/logs", "/var/log/fincore", T_NOV - D1 * 15)

    # ---- /srv, /var
    D("/srv/www", 0o755)
    D("/srv/www/internal", 0o755, "www-data", "www-data", T_SYS_HI)
    F("/srv/www/internal/index.html", "<!DOCTYPE html>\n<html><head><title>FinCore Internal</title></head>\n"
      "<body><h1>FinCore Internal Portal</h1><p>prod-fin-srv-01 - authorised staff only.</p>\n"
      "<ul><li><a href=\"/api/\">Ledger API</a></li></ul></body></html>\n", 0o644, "www-data", "www-data",
      T_SYS_HI)
    D("/var/backups", 0o755, mt=T_NOV)
    D("/var/backups/svc", 0o750, "svc_backup", "svc_backup", T_NOV - D1 * 20)
    F("/var/backups/dpkg.status.0", None, 0o644, mt=T_NOV, s=2214873, b=True)
    F("/var/backups/apt.extended_states.0", None, 0o644, mt=T_NOV, s=18204, b=True)
    for i, size in ((1, 466321), (2, 466102), (3, 465988)):
        F("/var/backups/dpkg.status.%d.gz" % i, None, 0o644, mt=T_NOV - D1 * 7 * i, s=size, b=True)
    D("/var/lib/postgresql", 0o700, "postgres", "postgres", T_SYS_HI)
    D("/var/lib/postgresql/14", 0o700, "postgres", "postgres", T_SYS_HI)
    D("/var/lib/postgresql/14/main", 0o700, "postgres", "postgres", T_NOV)

    # ---- logs
    D("/var/log", 0o775, "root", "syslog", T_NOV + D1 * 5)
    F("/var/log/auth.log", None, 0o640, "syslog", "adm", T_NOV + D1 * 5, s=48211, dyn="ghost:auth.log")
    F("/var/log/syslog", None, 0o640, "syslog", "adm", T_NOV + D1 * 5, s=131072, dyn="ghost:syslog")
    F("/var/log/kern.log", KERN_LOG, 0o640, "syslog", "adm", T_NOV + D1 * 3)
    F("/var/log/dpkg.log", "2026-11-14 04:11:09 status installed linux-image-5.15.0-91-generic:amd64 5.15.0-91.101\n"
      "2026-11-14 04:11:10 status installed postgresql-client-14:amd64 14.10-0ubuntu0.22.04.1\n"
      "2026-11-14 04:11:12 status installed nginx:amd64 1.18.0-6ubuntu14.4\n", 0o644, mt=T_NOV - D1 * 10)
    D("/var/log/apt", 0o755, mt=T_NOV - D1 * 10)
    F("/var/log/apt/history.log", "Start-Date: 2026-11-14  04:10:58\nCommandline: apt-get -y upgrade\n"
      "Requested-By: admin (1000)\nUpgrade: linux-image-generic:amd64 (5.15.0.89.91, 5.15.0.91.93), "
      "nginx:amd64 (1.18.0-6ubuntu14.3, 1.18.0-6ubuntu14.4)\nEnd-Date: 2026-11-14  04:12:03\n",
      0o644, mt=T_NOV - D1 * 10)
    D("/var/log/fincore", 0o755, "svc_payroll", "adm", T_NOV + D1 * 6)
    F("/var/log/fincore/ledger-api.log", LEDGER_LOG, 0o644, "svc_payroll", "adm", T_NOV + D1 * 6)
    D("/var/log/nginx", 0o755, "root", "adm", T_NOV + D1 * 6)
    F("/var/log/nginx/access.log", NGINX_ACCESS, 0o640, "www-data", "adm", T_NOV + D1 * 6)
    F("/var/log/nginx/error.log", "2026/11/29 03:22:10 [warn] 812#812: *41 upstream response is buffered to a "
      "temporary file while reading upstream, client: 10.24.8.44\n", 0o640, "www-data", "adm", T_NOV + D1 * 5)

    # ---- /proc
    for n, text in (
        ("version", "Linux version 5.15.0-91-generic (buildd@lcy02-amd64-045) (gcc (Ubuntu 11.4.0-1ubuntu1~22.04) "
         "11.4.0, GNU ld (GNU Binutils for Ubuntu) 2.38) #101-Ubuntu SMP Tue Nov 14 13:30:08 UTC 2023\n"),
        ("cpuinfo", CPUINFO), ("meminfo", MEMINFO),
        ("loadavg", "0.18 0.22 0.19 1/412 28831\n"),
        ("uptime", "283412.77 1089377.41\n"), ("mounts", PROC_MOUNTS),
        ("cmdline", "BOOT_IMAGE=/vmlinuz-5.15.0-91-generic root=UUID=5d1c4a8e-7b2f-4e61-9c0d-3a6f81b2e4d7 ro quiet\n")):
        F("/proc/" + n, text, 0o444, mt=T_RUN)

    # ---- /boot
    D("/boot", 0o755, mt=T_NOV - D1 * 10)
    for n, size in (("vmlinuz-5.15.0-91-generic", 11526656), ("initrd.img-5.15.0-91-generic", 62914560),
                    ("config-5.15.0-91-generic", 262114), ("System.map-5.15.0-91-generic", 6254318)):
        F("/boot/" + n, None, 0o600 if n.startswith(("vmlinuz", "System")) else 0o644, mt=T_NOV - D1 * 10,
          s=size, b=True)
    T.link("/boot/vmlinuz", "vmlinuz-5.15.0-91-generic", T_NOV - D1 * 10)
    T.link("/boot/initrd.img", "initrd.img-5.15.0-91-generic", T_NOV - D1 * 10)
    D("/boot/grub", 0o755, mt=T_NOV - D1 * 10)
    F("/boot/grub/grub.cfg", None, 0o444, mt=T_NOV - D1 * 10, s=9246, b=True)
    F("/boot/grub/grubenv", None, 0o644, mt=T_NOV - D1 * 10, s=1024, b=True)

    # ---- usr
    ensure_bins(T)
    for d in ("bin", "sbin", "lib", "share", "etc", "include", "src", "games"):
        D("/usr/local/" + d, 0o755, mt=T_SYS_LO)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pickle", default=DEFAULT_PICKLE, help="path to cowrie src/cowrie/data/fs.pickle")
    ap.add_argument("--out", default=os.path.join(ROOT, "backend", "data", "fs_seed.json"))
    a = ap.parse_args()
    if not os.path.exists(a.pickle):
        sys.exit("pickle not found: %s (clone https://github.com/cowrie/cowrie and pass --pickle)" % a.pickle)
    with open(a.pickle, "rb") as fh:
        raw = pickle.load(fh, encoding="utf8")
    root = convert(raw, "/", 0)
    T = Tree(root)
    for link, to in (("/bin", "usr/bin"), ("/sbin", "usr/sbin"), ("/lib", "usr/lib"), ("/lib64", "usr/lib64")):
        T.link(link, to, T_SYS_LO)
    T.dir("/usr/lib64", 0o755)
    build_persona(T)
    seed = {"version": 1, "hostname": HOSTNAME, "tree": root,
            "dyn_defaults": {"dyn:passwd": PASSWD, "dyn:group": GROUP, "dyn:history": HISTORY}}
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(seed, fh, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    print("wrote %s: %d bytes, %d nodes" % (a.out, os.path.getsize(a.out), T.count()))


if __name__ == "__main__":
    main()
