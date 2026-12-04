"""Phase 2 interaction pipeline & helpers (containment-safe, no OS execution)."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import time
import uuid
from typing import Any
from urllib.parse import urlsplit

import database
from ws_manager import DashboardHub

SHELL_PROMPT = "admin@prod-fin-srv-01:~$ "
SHELL_BANNER = (
    "Ubuntu 22.04.4 LTS (GNU/Linux 5.15.0-105-generic x86_64)\r\n"
    "\r\n"
    " * Documentation:  https://help.ubuntu.com\r\n"
    " * Management:     https://landscape.canonical.com\r\n"
    " * Support:        https://ubuntu.com/pro\r\n"
    "\r\n"
    "Last login: Tue Dec  2 03:41:18 2026 from 10.24.0.12\r\n"
)

_WEAK_CREDS = frozenset({
    ("admin", "admin123"),
    ("admin", "admin"),
    ("admin", "password"),
    ("admin", "123456"),
    ("administrator", "admin123"),
    ("root", "root"),
    ("root", "toor"),
    ("svc_payroll", "payroll123"),
})

_SQLI_RE = re.compile(
    r"('|\")\s*(or|and)\s*['\"\d]|1\s*=\s*1|union\s+select|--\s*$|;\s*drop\s+",
    re.IGNORECASE,
)

DECOY_COOKIE_NAME = "fincore_sid"

DECOY_DASHBOARD_PAYLOAD: dict[str, Any] = {
    "host": "prod-fin-srv-01",
    "hostname": "prod-fin-srv-01.corp.fincore.internal",
    "os": "Ubuntu 22.04.4 LTS (GNU/Linux 5.15.0-105-generic x86_64)",
    "region": "us-east-1a",
    "uptime": "47d 14h 22m",
    "load": "0.42, 0.38, 0.31",
    "services": [
        {"name": "fincore-ledger-api", "status": "active (running)", "port": "8443/tcp", "pid": "1842"},
        {"name": "postgresql@15-main", "status": "active (running)", "port": "5432/tcp", "pid": "1104"},
        {"name": "nginx-internal-gw", "status": "active (running)", "port": "80/443", "pid": "942"},
        {"name": "payroll-batch-sync", "status": "scheduled (cron)", "port": "local", "pid": "2109"},
    ],
    "db_notice": "postgresql://svc_payroll:FinC0re_Pr0d#2025@10.24.8.14:5432/fincore_prod",
    "db": {
        "host": "db-admin.corp.fincore.internal (10.24.8.14:5432)",
        "connection_string": "postgresql://svc_payroll:FinC0re_Pr0d#2025@10.24.8.14:5432/fincore_prod",
    },
    "db_admin": {
        "label": "FinCore Internal DB Admin",
        "endpoint": "postgresql://svc_payroll@10.24.8.14:5432/fincore_prod",
        "note": "Credentials rotated in /opt/backups/.env.bak",
    },
    "bait_files": [
        {
            "name": "Q4_payroll_backup.html",
            "path": "/opt/backups/Q4_payroll_backup.html",
            "size": "248 KB",
            "modified": "2026-11-28 22:10 UTC",
            "note": "Finance Q4 payroll reconciliation export",
        },
        {
            "name": "readme_temp.txt",
            "path": "/opt/backups/readme_temp.txt",
            "size": "1.2 KB",
            "modified": "2026-11-30 09:15 UTC",
            "note": "Migration operator handover notes & archive hint",
        },
        {
            "name": ".env.bak",
            "path": "/opt/backups/.env.bak",
            "size": "612 B",
            "modified": "2026-11-25 03:14 UTC",
            "note": "Pre-migration service environment snapshot",
        },
    ],
}


def extract_client_ip(
    headers: Any,
    direct_host: str | None,
    *,
    demo_mode: bool,
) -> str:
    """Resolve client IP safely. Only trust X-Demo-Client-IP when DEMO_MODE=true."""
    candidates: list[str] = []
    if demo_mode:
        demo_ip = headers.get("x-demo-client-ip", "")
        if demo_ip:
            candidates.append(demo_ip.strip())
    real_ip = headers.get("x-real-ip", "")
    if real_ip:
        candidates.append(real_ip.strip())
    if direct_host:
        candidates.append(direct_host.strip())

    for raw in candidates:
        try:
            return str(ipaddress.ip_address(raw))
        except ValueError:
            continue
    return "0.0.0.0"


def sign_cookie(session_id: str, secret: str, *, authenticated: bool = False) -> str:
    auth_flag = "1" if authenticated else "0"
    payload = f"{session_id}.{auth_flag}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_cookie(token: str | None, secret: str) -> tuple[str, bool] | None:
    """Return (session_id, is_authenticated) if signature is valid, else None."""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    sid, auth_flag, sig = parts
    if auth_flag not in ("0", "1"):
        return None
    try:
        uuid.UUID(sid)
    except ValueError:
        return None
    payload = f"{sid}.{auth_flag}"
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    # Compare bytes: str comparison raises TypeError on non-ASCII input (attacker-controlled cookie).
    if not hmac.compare_digest(sig.encode("utf-8", "replace"), expected.encode("utf-8")):
        return None
    return sid, (auth_flag == "1")


def is_decoy_auth_accepted(username: str, password: str) -> bool:
    pair = (username.strip().lower(), password.strip())
    if pair in _WEAK_CREDS:
        return True
    return bool(_SQLI_RE.search(username) or _SQLI_RE.search(password))


def clean_db_text(text: str, max_len: int = 4096) -> str:
    """Make attacker text safe for PostgreSQL: drop NUL bytes, replace lone surrogates, bound the length."""
    return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")[:max_len]


def _sanitize_for_terminal(text: str) -> str:
    """Strip non-printable control characters except tab/space to prevent terminal escape injection."""
    return "".join(ch for ch in text if ch == "\t" or (32 <= ord(ch) <= 126))


def run_trivial_echo_shell(raw_cmd: str) -> tuple[str, bool]:
    """Phase 2 trivial echo shell (no OS execution; Phase 3 replaces with Tier-1 cache + LLM).

    Returns (terminal_output, should_close).
    """
    cmd = _sanitize_for_terminal(raw_cmd[:4096]).strip()
    if not cmd:
        return "", False

    lower = cmd.lower()
    if lower in ("exit", "logout", "quit"):
        return "logout\r\n", True
    if lower == "clear":
        return "\x1b[2J\x1b[H", False
    if lower == "help":
        return (
            "GNU bash, version 5.1.16(1)-release (x86_64-pc-linux-gnu)\r\n"
            "Available commands: help, echo, clear, exit\r\n"
        ), False
    if lower.startswith("echo "):
        return f"{cmd[5:]}\r\n", False

    return f"prod-fin-srv-01:~$ [echo] {cmd}\r\n", False


async def record_and_broadcast(
    pool: Any,
    hub: DashboardHub,
    session: dict[str, Any],
    *,
    event_type: str,
    input_payload: str,
    response_text: str,
    source: str,
    started_monotonic: float,
    command_class: str | None = None,
    delay_ms: int | None = None,
    latency_ms: int | None = None,
    mitre_id: str | None = None,
    mitre_name: str | None = None,
) -> dict[str, Any]:
    if latency_ms is None:
        latency_ms = max(0, int((time.monotonic() - started_monotonic) * 1000))
    event = await database.log_event(
        pool,
        session_id=session["id"],
        event_type=event_type,
        input_payload=clean_db_text(input_payload, 4096),
        response_text=clean_db_text(response_text, 8192),
        source=source,
        latency_ms=latency_ms,
        mitre_id=mitre_id,
        mitre_name=mitre_name,
        command_class=command_class,
        delay_ms=delay_ms,
    )
    enriched = {
        **event,
        "ip": session["ip"],
        "surface": session["surface"],
        "actor": session["actor"],
        "depth": session["depth"],
        "blocked": session["blocked"],
    }
    await hub.broadcast("event", session["id"], enriched)
    return enriched


# ---------------------------------------------------------------------------
# Defender (dashboard) authentication helpers
# ---------------------------------------------------------------------------

DASH_COOKIE_NAME = "bt_dash"


def token_matches(supplied: str | None, expected: str) -> bool:
    """Constant-time token comparison that cannot raise on non-ASCII input."""
    if not supplied or not expected:
        return False
    return hmac.compare_digest(supplied.encode("utf-8", "replace"), expected.encode("utf-8"))


def sign_dash_cookie(secret: str, ttl_s: int, now: float | None = None) -> str:
    exp = int((time.time() if now is None else now) + ttl_s)
    payload = f"v1.{exp}"
    sig = hmac.new(secret.encode("utf-8"), f"dash.{payload}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_dash_cookie(token: str | None, secret: str, now: float | None = None) -> bool:
    if not token:
        return False
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "v1" or not parts[1].isdigit():
        return False
    expected = hmac.new(secret.encode("utf-8"), f"dash.v1.{parts[1]}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(parts[2].encode("utf-8", "replace"), expected.encode("utf-8")):
        return False
    return int(parts[1]) > (time.time() if now is None else now)


def _hostname(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return (urlsplit("//" + value.strip()).hostname or "").lower() or None
    except ValueError:
        return None


def host_allowed(host_header: str | None, allowed: tuple[str, ...]) -> bool:
    """DNS-rebinding guard: the Host header of defender requests must be a known local name."""
    host = _hostname(host_header)
    return host is not None and host in allowed


def origin_allowed(origin_header: str | None, allowed: tuple[str, ...]) -> bool:
    """Browsers always send Origin on WebSocket handshakes and cross-site POSTs; reject foreign ones.

    A missing Origin (curl, scripts) is accepted: those callers still need the token or cookie.
    """
    if origin_header is None:
        return True
    if origin_header == "null":
        return False
    try:
        host = (urlsplit(origin_header.strip()).hostname or "").lower()
    except ValueError:
        return False
    return host in allowed
