#!/usr/bin/env python3
"""Standalone checks for backend/data/fs_seed.json (stdlib only)."""
import calendar
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PATH = os.path.join(ROOT, "backend", "data", "fs_seed.json")
LIMIT = calendar.timegm((2026, 12, 1, 0, 0, 0))
DYN_OK = {"ghost:auth.log", "ghost:syslog", "dyn:passwd", "dyn:group", "dyn:history"}

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS" if cond else "FAIL"), name, ("- " + str(detail)) if (detail and not cond) else "")


def walk(n, path, seen, errs, out):
    if id(n) in seen:
        errs.append("cycle at " + path)
        return
    seen = seen | {id(n)}
    out[path] = n
    t = n.get("t")
    if t not in ("d", "f", "l"):
        errs.append("bad type %s %s" % (t, path))
        return
    for k in ("m", "mt"):
        if not isinstance(n.get(k), int) or isinstance(n.get(k), bool):
            errs.append("bad %s at %s" % (k, path))
    for k in ("u", "g"):
        if not isinstance(n.get(k), str) or not n[k]:
            errs.append("bad %s at %s" % (k, path))
    if isinstance(n.get("mt"), int) and n["mt"] > LIMIT:
        errs.append("mtime after limit " + path)
    allowed = {"t", "m", "u", "g", "mt"}
    if t == "d":
        allowed |= {"c"}
        if not isinstance(n.get("c"), dict):
            errs.append("dir without c " + path)
            return
        for name, kid in n["c"].items():
            if not name or "/" in name or name in (".", ".."):
                errs.append("bad name %r in %s" % (name, path))
            walk(kid, path.rstrip("/") + "/" + name, seen, errs, out)
    elif t == "f":
        allowed |= {"s", "x", "b", "dyn"}
        if not isinstance(n.get("s"), int):
            errs.append("file without int s " + path)
        if "x" in n:
            if not isinstance(n["x"], str) or "\x00" in n["x"]:
                errs.append("bad x " + path)
        if "b" in n and n["b"] is not True:
            errs.append("bad b " + path)
        if "dyn" in n:
            if n["dyn"] not in DYN_OK:
                errs.append("bad dyn tag %s %s" % (n["dyn"], path))
            if "x" in n:
                errs.append("dyn file has x " + path)
    else:
        allowed |= {"to"}
        if not isinstance(n.get("to"), str) or not n["to"]:
            errs.append("symlink target not str " + path)
    extra = set(n) - allowed
    if extra:
        errs.append("unexpected keys %s at %s" % (sorted(extra), path))


def main():
    raw = open(PATH, "rb").read()
    check("json size <= 2.2 MB", len(raw) <= 2_200_000, len(raw))
    check("json size >= 300 KB", len(raw) >= 300_000, len(raw))
    text = raw.decode("utf-8")
    seed = json.loads(text)
    check("top-level keys", seed.get("version") == 1 and seed.get("hostname") == "prod-fin-srv-01"
          and "tree" in seed and "dyn_defaults" in seed)
    nodes, errs = {}, []
    walk(seed["tree"], "/", frozenset(), errs, nodes)
    check("schema valid, no cycles, mtimes <= 2026-12-01", not errs, errs[:5])
    check("root is dir", seed["tree"]["t"] == "d")

    def node(p):
        return nodes.get(p)

    def attrs(p, mode, u, g):
        n = node(p)
        ok = n is not None and n["m"] == mode and n["u"] == u and n["g"] == g
        check("%s %s %s:%s" % (p, oct(mode), u, g), ok, None if n is None else (oct(n["m"]), n["u"], n["g"]))

    attrs("/root", 0o700, "root", "root")
    attrs("/home/admin", 0o750, "admin", "admin")
    attrs("/home/admin_rajesh", 0o750, "admin_rajesh", "admin_rajesh")
    attrs("/home/priya.nair", 0o750, "priya.nair", "priya.nair")
    attrs("/etc/shadow", 0o640, "root", "shadow")
    attrs("/etc/sudoers", 0o440, "root", "root")
    attrs("/tmp", 0o1777, "root", "root")
    attrs("/opt/backups", 0o755, "root", "backup")
    attrs("/opt/backups/readme_temp.txt", 0o644, "root", "backup")
    attrs("/opt/backups/.env.bak", 0o640, "root", "backup")
    attrs("/opt/backups/Q4_payroll_backup.html", 0o644, "root", "backup")
    attrs("/opt/backups/fincore_ledger_2026Q4.zip", 0o640, "root", "backup")
    attrs("/opt/backups/nightly_backup.log", 0o644, "svc_backup", "backup")
    attrs("/opt/scripts/nightly_backup.sh", 0o755, "svc_backup", "svc_backup")
    attrs("/var/lib/postgresql", 0o700, "postgres", "postgres")

    required = """/etc/hostname /etc/hosts /etc/os-release /etc/issue /etc/issue.net /etc/lsb-release
/etc/resolv.conf /etc/fstab /etc/crontab /etc/ssh/sshd_config /etc/passwd /etc/group
/home/admin/.bashrc /home/admin/.profile /home/admin/.bash_logout /home/admin/.ssh/authorized_keys
/home/admin/.ssh/known_hosts /home/admin/.viminfo /home/admin/notes.txt /home/admin/.bash_history
/home/admin_rajesh/.bashrc /home/priya.nair/.profile /opt/backups/old_configs/nginx.conf.2026-09
/opt/backups/old_configs/app.properties.2026-09 /opt/fincore/bin /opt/fincore/conf/application.yml
/opt/fincore/logs /srv/www/internal/index.html /var/backups /var/log/auth.log /var/log/syslog
/var/log/kern.log /var/log/dpkg.log /var/log/apt/history.log /var/log/fincore/ledger-api.log
/var/log/nginx/access.log /var/log/nginx/error.log /proc/version /proc/cpuinfo /proc/meminfo
/proc/loadavg /proc/uptime /proc/mounts /dev/null /dev/zero /dev/tty /dev/urandom /dev/random
/bin /sbin /lib /lib64 /usr/bin /usr/sbin /usr/local/bin /usr/share /boot /boot/grub /root/.bashrc /root/.profile
/usr/bin/ls /usr/bin/cat /usr/bin/bash /usr/bin/grep /usr/bin/sed /usr/bin/awk /usr/bin/find /usr/bin/curl
/usr/bin/wget /usr/bin/python3 /usr/bin/perl /usr/bin/vi /usr/bin/nano /usr/bin/ssh /usr/bin/scp /usr/bin/sudo
/usr/bin/su /usr/bin/ps /usr/bin/top /usr/bin/tar /usr/bin/gzip /usr/bin/zip /usr/bin/unzip""".split()
    missing = [p for p in required if p not in nodes]
    check("required paths exist", not missing, missing)
    check("/bin,/sbin,/lib,/lib64 are symlinks", all(node(p) and node(p)["t"] == "l" for p in
                                                      ("/bin", "/sbin", "/lib", "/lib64")))
    check("/usr/bin has >= 120 entries", len(node("/usr/bin")["c"]) >= 120)
    check("no gcc/make", not any(n in node("/usr/bin")["c"] for n in ("gcc", "make", "cc", "g++")))
    check("/opt/fincore/logs -> /var/log/fincore", node("/opt/fincore/logs") and
          node("/opt/fincore/logs").get("to") == "/var/log/fincore")

    env = (node("/opt/backups/.env.bak") or {}).get("x", "")
    check(".env.bak creds", "DB_USER=svc_payroll" in env and "DB_PASS=FinC0re_Pr0d#2025" in env
          and "DB_HOST=10.24.8.14" in env and "STAGING_DB_HOST=finance-db-02" in env)
    html = node("/opt/backups/Q4_payroll_backup.html")
    check("html placeholder size", html and html["s"] == 253952 and 1000 < len(html["x"]) <= 1700)
    zp = node("/opt/backups/fincore_ledger_2026Q4.zip")
    check("zip placeholder", zp and zp.get("b") is True and zp["s"] == 18432771 and "x" not in zp)
    check("dead-end password in old app.properties",
          "Fc!Prod_2026-09" in (node("/opt/backups/old_configs/app.properties.2026-09") or {}).get("x", ""))
    check("readme mentions pattern", "FinCore-<quarter><year>!" in (node("/opt/backups/readme_temp.txt") or {}).get("x", ""))
    check("crontab runs backup as svc_backup", re.search(r"svc_backup\s+/opt/scripts/nightly_backup\.sh",
                                                          (node("/etc/crontab") or {}).get("x", "")))
    check("/etc/hostname", (node("/etc/hostname") or {}).get("x") == "prod-fin-srv-01\n")

    expected = {"/var/log/auth.log": "ghost:auth.log", "/var/log/syslog": "ghost:syslog",
                "/etc/passwd": "dyn:passwd", "/etc/group": "dyn:group",
                "/home/admin/.bash_history": "dyn:history"}
    check("dyn tags correct", all(node(p) and node(p).get("dyn") == t and "x" not in node(p)
                                  for p, t in expected.items()))
    dd = seed["dyn_defaults"]
    check("dyn_defaults keys", set(dd) >= {"dyn:passwd", "dyn:group", "dyn:history"})
    pw, gr = dd["dyn:passwd"], dd["dyn:group"]
    check("passwd admin/root uids", "admin:x:1000:1000:" in pw and "root:x:0:0:" in pw)
    gids = {l.split(":")[2] for l in gr.splitlines() if l}
    pw_gids = {l.split(":")[3] for l in pw.splitlines() if l}
    check("every passwd gid exists in group", pw_gids <= gids, pw_gids - gids)
    check("sudo group members; no docker", re.search(r"^sudo:x:27:admin,admin_rajesh$", gr, re.M)
          and "docker" not in gr)
    check("passwd users present", all(u in pw for u in (
        "postgres:x:114", "svc_payroll:x:997", "svc_backup:x:998", "admin_rajesh:x:1001", "priya.nair:x:1002")))
    check("history has key commands", all(c in dd["dyn:history"] for c in (
        "cd /opt/backups", "cat readme_temp.txt", "sudo -l", "psql -h 10.24.8.14 -U svc_payroll fincore_prod",
        "systemctl status fincore-ledger-api")) and len(dd["dyn:history"].splitlines()) >= 22)

    low = text.lower()
    bad = [w for w in ("cowrie", "honeypot", "kippo", "svr04", "phil") if w in low]
    check("no banned words", not bad, bad)

    ubuntu = "".join((node(p) or {}).get("x", "") for p in ("/etc/os-release", "/etc/issue", "/etc/lsb-release"))
    check("ubuntu 22.04 identity", "Ubuntu 22.04" in ubuntu and "jammy" in ubuntu)
    check("no Debian-isms", not re.search(r"Debian GNU|bookworm|bullseye|Debian \d", ubuntu))

    n_ok = sum(results)
    print("\n%d/%d checks passed (%d nodes)" % (n_ok, len(results), len(nodes)))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
