#!/usr/bin/env python3
"""Standalone unit tests for decoy-container/ghost_admin.py (Module 3). No pytest needed."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "decoy-container"))
import ghost_admin as g  # noqa: E402

FAILS = []
LINE_RE = re.compile(r"^[A-Z][a-z]{2} [ 0-9]\d \d\d:\d\d:\d\d prod-fin-srv-01 \S+: ")
ISO_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
WED = datetime(2026, 12, 2, 14, 30, 5)


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else "  -> " + str(detail)))
    if not cond:
        FAILS.append(name)


def tmp():
    return tempfile.mkdtemp(prefix="ghost_t_")


def lines(d, name):
    with open(os.path.join(d, name), encoding="utf-8") as fh:
        return fh.read().splitlines()


def ascending_not_future(d, name, now):
    prev = None
    for ln in lines(d, name):
        t = g.parse_log_ts(ln, now)
        if t is None:
            return False, "unparsable: " + ln
        if t > now:
            return False, "future: " + ln
        if prev and t < prev:
            return False, "non-monotonic: " + ln
        prev = t
    return True, ""


def all_match(d, name):
    bad = [ln for ln in lines(d, name) if not LINE_RE.match(ln)]
    return not bad, bad[:2]


def main():
    # --- 1. first-start seeding
    d = tmp()
    w = g.GhostWorld(d, seed=1234)
    t0 = time.time()
    w.step(WED)
    el = time.time() - t0
    check("seed is quick (<2s)", el < 2.0, el)
    names = ["heartbeat.log", "auth.log", "syslog", "sessions.json", "processes.json", "boot_time"]
    check("seed creates all 6 files", all(os.path.exists(os.path.join(d, n)) for n in names),
          os.listdir(d))
    for f in ("auth.log", "syslog"):
        n = len(lines(d, f))
        check(f"{f} line count 350-500", 350 <= n <= 500, n)
        ok, why = ascending_not_future(d, f, WED)
        check(f"{f} ascending and not in future", ok, why)
        ok, bad = all_match(d, f)
        check(f"{f} lines match Ubuntu regex", ok, bad)
        first = g.parse_log_ts(lines(d, f)[0], WED)
        check(f"{f} spans ~48h", first is not None and timedelta(hours=40) < WED - first <= timedelta(hours=48),
              first)
    auth = "\n".join(lines(d, "auth.log"))
    sysl = "\n".join(lines(d, "syslog"))
    for pat, label in ((r"Accepted publickey for admin_rajesh from 10\.24\.0\.12 port \d+ ssh2: RSA SHA256:", "accepted"),
                       (r"sudo:  \S+ : TTY=pts/\d ; PWD=/home/\S+ ; USER=\S+ ; COMMAND=", "sudo"),
                       (r"CRON\[\d+\]: pam_unix\(cron:session\): session opened for user svc_backup\(uid=998\) by "
                        r"\(uid=0\)", "cron session"),
                       (r"Failed password for", "failed password"),
                       (r"session closed for user", "session closed"),
                       (r"systemd-logind\[\d+\]: New session \d+ of user", "logind new")):
        check("auth.log has " + label, re.search(pat, auth) is not None)
    check("syslog has cron CMD", re.search(r"\(svc_backup\) CMD \(/opt/scripts/nightly_backup\.sh\)", sysl) is not None)
    check("syslog has ledger-api lines", "fincore-ledger-api[1842]:" in sysl)
    check("syslog has postgres lines", "postgres[" in sysl)
    check("no attacker user 'admin' in logs",
          not re.search(r"(?:for|user|Invalid user) admin(?![\w.])", auth + sysl))
    sj = json.load(open(os.path.join(d, "sessions.json")))
    ok = isinstance(sj.get("sessions"), list) and ISO_RE.match(sj.get("updated", "")) and 1 <= len(sj["sessions"]) <= 3
    for s in sj["sessions"]:
        ok = ok and set(s) == {"user", "tty", "from", "login", "idle_s"} and isinstance(s["idle_s"], int) \
            and ISO_RE.match(s["login"]) and s["user"] in ("admin_rajesh", "priya.nair") \
            and g._parse_iso(s["login"]) <= WED
    check("sessions.json shape", ok, sj)
    for s in sj["sessions"]:
        ok = re.search(r"Accepted \w+ for %s from %s port \d+" % (re.escape(s["user"]), re.escape(s["from"])), auth)
        check("session login has Accepted line (" + s["user"] + ")", ok is not None)
    pj = json.load(open(os.path.join(d, "processes.json")))
    keys = {"pid", "user", "cpu", "mem", "vsz", "rss", "tty", "stat", "start", "time", "cmd"}
    procs = pj["processes"]
    ok = ISO_RE.match(pj["boot"]) and 55 <= len(procs) <= 70 and all(set(p) == keys for p in procs)
    ok = ok and all(isinstance(p["pid"], int) and isinstance(p["cpu"], float) and isinstance(p["mem"], float)
                    and isinstance(p["vsz"], int) and isinstance(p["rss"], int) for p in procs)
    check("processes.json shape and 55-70 entries (%d)" % len(procs), ok)
    check("processes unique pids, init+ledger present",
          len({p["pid"] for p in procs}) == len(procs) and procs[0]["pid"] == 1
          and any(p["pid"] == 1842 for p in procs))
    check("no attacker bash in processes", not any(p["user"] == "admin" for p in procs))
    bt = open(os.path.join(d, "boot_time")).read()
    boot = g._parse_iso(bt)
    check("boot_time ISO, 40-55 days ago", ISO_RE.match(bt.strip()) and timedelta(days=39.9) < WED - boot <
          timedelta(days=55.1) and pj["boot"] == bt.strip())
    check("sshd children of sessions in ps",
          all(any(p["cmd"] == "sshd: %s@%s" % (s["user"], s["tty"]) for p in procs) for s in sj["sessions"]))

    # --- 2. step appends, heartbeat fresh
    before = {f: len(lines(d, f)) for f in ("auth.log", "syslog")}
    hb0 = len(lines(d, "heartbeat.log"))
    now = WED
    added = 0
    for i in range(1, 121):
        now = WED + timedelta(seconds=i)
        added += w.step(now)
    check("step appends lines", added > 0 and len(lines(d, "auth.log")) + len(lines(d, "syslog")) >
          sum(before.values()), added)
    check("heartbeat grows", len(lines(d, "heartbeat.log")) > hb0 + 15)
    check("heartbeat mtime fresh", time.time() - os.path.getmtime(os.path.join(d, "heartbeat.log")) < 30)
    for f in ("auth.log", "syslog"):
        ok, why = ascending_not_future(d, f, now)
        check(f"{f} still ascending after steps", ok, why)
        ok, bad = all_match(d, f)
        check(f"{f} still matches regex after steps", ok, bad)
    mode = os.stat(os.path.join(d, "auth.log")).st_mode & 0o777
    check("files readable by others", all(os.stat(os.path.join(d, n)).st_mode & 0o044 == 0o044 for n in names), oct(mode))
    check("no stray tmp files", not [n for n in os.listdir(d) if n.endswith(".tmp")], os.listdir(d))

    # --- 3. restart does not re-seed / change boot
    snap_first = lines(d, "auth.log")[0]
    cnt = len(lines(d, "auth.log"))
    w2 = g.GhostWorld(d, seed=999)
    w2.step(now + timedelta(seconds=5))
    check("restart keeps boot_time", open(os.path.join(d, "boot_time")).read() == bt)
    check("restart does not re-seed", lines(d, "auth.log")[0] == snap_first and len(lines(d, "auth.log")) >= cnt)
    for i in range(1, 60):
        w2.step(now + timedelta(seconds=5 + i * 3))
    now = now + timedelta(seconds=5 + 59 * 3)
    ok, why = ascending_not_future(d, "auth.log", now)
    check("auth.log ascending after restart", ok, why)
    sj2 = json.load(open(os.path.join(d, "sessions.json")))
    check("restart keeps >=1 session", len(sj2["sessions"]) >= 1)
    pj2 = json.load(open(os.path.join(d, "processes.json")))
    check("restart keeps boot in processes.json", pj2["boot"] == bt.strip())
    shutil.rmtree(d, ignore_errors=True)

    # --- 4. truncation
    d = tmp()
    old = (g.MAX_LOG_BYTES, g.KEEP_LINES)
    g.MAX_LOG_BYTES, g.KEEP_LINES = 30000, 120
    try:
        w = g.GhostWorld(d, seed=7)
        base = datetime(2026, 12, 3, 9, 0, 0)
        w.step(base)
        sizes = []
        for i in range(1, 6000):
            w.step(base + timedelta(seconds=i))
            if i % 100 == 0:
                sizes.append(max(os.path.getsize(os.path.join(d, f)) for f in ("auth.log", "syslog")))
        end = base + timedelta(seconds=5999)
        check("truncation keeps files under cap", max(sizes) <= 30000 + 3000, max(sizes))
        check("truncation happened", len(lines(d, "auth.log")) < 600)
        for f in ("auth.log", "syslog"):
            ok, why = ascending_not_future(d, f, end)
            check(f"{f} ascending after truncation", ok, why)
    finally:
        g.MAX_LOG_BYTES, g.KEEP_LINES = old
    shutil.rmtree(d, ignore_errors=True)

    # --- 5. atomicity under concurrency
    d = tmp()
    w = g.GhostWorld(d, seed=5)
    w.step(WED)
    stop = threading.Event()
    errs, reads = [], [0]

    def reader():
        while not stop.is_set():
            for n in ("sessions.json", "processes.json"):
                try:
                    with open(os.path.join(d, n), encoding="utf-8") as fh:
                        txt = fh.read()
                except OSError:
                    continue  # momentary replace lock on Windows
                try:
                    json.loads(txt)
                    reads[0] += 1
                except ValueError as exc:
                    errs.append((n, str(exc), txt[:80]))

    th = threading.Thread(target=reader)
    th.start()
    t_end = time.time() + 3
    i = 0
    while time.time() < t_end:
        i += 1
        w.step(WED + timedelta(seconds=i * 11))
    stop.set()
    th.join()
    check("atomic JSON writes (no partial reads, %d reads, %d steps)" % (reads[0], i), not errs and reads[0] > 50,
          errs[:1])
    shutil.rmtree(d, ignore_errors=True)

    # --- 6. corrupt / missing files regenerate
    d = tmp()
    w = g.GhostWorld(d, seed=11)
    w.step(WED)
    for n in ("sessions.json", "processes.json", "boot_time"):
        with open(os.path.join(d, n), "w") as fh:
            fh.write("{garbage")
    w = g.GhostWorld(d, seed=12)
    w.step(WED + timedelta(seconds=30))
    ok = True
    try:
        json.load(open(os.path.join(d, "sessions.json")))
        json.load(open(os.path.join(d, "processes.json")))
        g._parse_iso(open(os.path.join(d, "boot_time")).read())
    except Exception as exc:
        ok = False
        print(exc)
    check("corrupt json/boot_time regenerated", ok)
    os.remove(os.path.join(d, "syslog"))
    w = g.GhostWorld(d, seed=13)
    w.step(WED + timedelta(seconds=60))
    check("missing syslog re-seeded", 350 <= len(lines(d, "syslog")) <= 500)
    shutil.rmtree(d, ignore_errors=True)

    # --- 7. rates: weekday business hours vs weekend 03:00 UTC
    counts = {}
    for label, start in (("weekday 10:00", datetime(2026, 12, 2, 10, 0, 0)),
                         ("saturday 03:00", datetime(2026, 11, 28, 3, 0, 0))):
        d = tmp()
        w = g.GhostWorld(d, seed=21)
        w.step(start)
        n = 0
        for i in range(1, 1801):
            n += w.step(start + timedelta(seconds=i))
        counts[label] = n
        shutil.rmtree(d, ignore_errors=True)
    check("business-hour rate > 3x weekend-night rate %s" % counts,
          counts["weekday 10:00"] > 3 * counts["saturday 03:00"] > 0)

    # --- 8. many seeds / dates: counts in range, determinism, year rollover
    bad = []
    for sd, when in ((1, datetime(2026, 1, 1, 3, 0, 0)), (2, datetime(2026, 12, 6, 2, 0, 0)),
                     (3, datetime(2026, 3, 9, 9, 15, 0)), (4, datetime(2026, 7, 15, 23, 59, 0)),
                     (5, WED), (6, datetime(2026, 12, 5, 18, 45, 0)), (7, datetime(2026, 12, 2, 5, 31, 22)),
                     (8, datetime(2026, 2, 28, 12, 0, 0)), (9, datetime(2026, 10, 4, 8, 0, 0)),
                     (10, datetime(2026, 11, 30, 16, 20, 0)), (11, datetime(2026, 5, 20, 1, 30, 0)),
                     (12, datetime(2026, 9, 12, 13, 0, 0))):
        d = tmp()
        w = g.GhostWorld(d, seed=sd)
        w.step(when)
        a, s = len(lines(d, "auth.log")), len(lines(d, "syslog"))
        ok1, w1 = ascending_not_future(d, "auth.log", when)
        ok2, w2_ = ascending_not_future(d, "syslog", when)
        nsess = len(json.load(open(os.path.join(d, "sessions.json")))["sessions"])
        if not (350 <= a <= 500 and 350 <= s <= 500 and ok1 and ok2 and 1 <= nsess <= 3):
            bad.append((sd, when.isoformat(), a, s, w1 or w2_, nsess))
        shutil.rmtree(d, ignore_errors=True)
    check("12 seeds/dates: counts 350-500, ordered, 1-3 sessions", not bad, bad)
    outs = []
    for _ in range(2):
        d = tmp()
        g.GhostWorld(d, seed=42).step(WED)
        outs.append(lines(d, "auth.log") + lines(d, "syslog"))
        shutil.rmtree(d, ignore_errors=True)
    check("deterministic for a given seed", outs[0] == outs[1])

    # --- 9. never raises: unwritable dir
    w = g.GhostWorld(os.path.join(tmp(), "nope", "\0bad"), seed=1)
    try:
        w.step(WED)
        w.step(WED + timedelta(seconds=40))
        ok = True
    except Exception as exc:
        ok = False
        print(exc)
    check("step never raises on bad dir", ok)

    print()
    print("RESULT: %s (%d failure(s))" % ("FAIL" if FAILS else "PASS", len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
