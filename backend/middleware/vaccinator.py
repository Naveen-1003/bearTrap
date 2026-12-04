"""Auto-Vaccination Engine (Module 4): safe attack detection, Nginx rule generation, and reload handoff.

Safety invariants:
1. Attacker input is NEVER interpolated raw into Nginx config.
2. Signatures must come from validated/escaped patterns (max 120 chars, no `{ } ; " ' \\n \\r \\`).
3. Every generated Nginx line is checked against the exact whitelist grammar enforced by
   `nginx/reload_watcher.sh` before being written to `/exchange`.
4. Private, loopback, and Docker gateway IPs are never emitted in `deny <ip>;`.
5. Each candidate written to `/exchange/auto_vaccine.conf.new` is the COMPLETE active rule set
   with `# id: <uuid>` on line 1, written atomically via `os.replace`, and confirmed via `result.json`.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

log = logging.getLogger("beartrap.vaccinator")

DEFAULT_SIGNATURES_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "signatures.json")

_FORBIDDEN_SIG_CHARS = frozenset({"{", "}", ";", '"', "'", "\n", "\r", "\\", "`", "$"})
_SIG_ALLOWED_RE = re.compile(r"^[A-Za-z0-9%._ /()|+=:-]{1,120}$")

# Exact line grammar mirrored from nginx/reload_watcher.sh
_IP_RE = r"[0-9a-fA-F:./]{3,45}"
_PATH_RE = r"/[A-Za-z0-9/._-]{0,99}"
_SIG_RE = r"[A-Za-z0-9%._ /()|+=:'-]{1,120}"
_GRAMMAR_RE = re.compile(
    rf"^(#.*|deny {_IP_RE};|location = {_PATH_RE} \{{ return 403; \}}|"
    rf'if \(\$(request_uri|args) ~\* "{_SIG_RE}"\) \{{ return 403; \}})$'
)


@dataclass(frozen=True)
class SignatureSpec:
    id: str
    attack: str
    label: str
    detect_re: re.Pattern[str]
    signature: str
    nginx_target: str = "request_uri"


@dataclass(frozen=True)
class Detection:
    attack: str
    signature: str
    nginx_rule: str
    iptables_rule: str
    label: str


_ALLOWLIST_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("::/128"),
)


def is_allowlisted_ip(ip: str | None) -> bool:
    """True for loopback, RFC1918 private (incl. Docker bridge/gateway), link-local, or invalid IPs."""
    if not ip:
        return True
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return True
    return any(addr in net for net in _ALLOWLIST_NETS)


def validate_signature(sig: str) -> bool:
    if not sig or len(sig) > 120:
        return False
    if any(ch in _FORBIDDEN_SIG_CHARS for ch in sig):
        return False
    return bool(_SIG_ALLOWED_RE.fullmatch(sig))


def validate_nginx_rule(rule_text: str) -> bool:
    """Validate every non-empty line against the reload_watcher.sh whitelist grammar."""
    if not rule_text or not rule_text.strip():
        return False
    lines = [ln.strip() for ln in rule_text.splitlines() if ln.strip()]
    if not lines:
        return False
    for ln in lines:
        if any(ch in ln for ch in ("\n", "\r", "`")):
            return False
        if not _GRAMMAR_RE.fullmatch(ln):
            return False
        # Extra check for signature length and forbidden single quotes inside if (...)
        m = re.match(r'^if \(\$(?:request_uri|args) ~\* "([^"]+)"\) \{ return 403; \}$', ln)
        if m and not validate_signature(m.group(1)):
            return False
    return True


def build_iptables_snippet(ip: str | None) -> str:
    if is_allowlisted_ip(ip):
        safe_ip = re.sub(r"[^0-9a-fA-F:.]", "", ip or "internal")[:45] or "internal"
        return f"# internal/gateway IP {safe_ip} allow-listed (use Nginx technique rule)"
    clean = str(ipaddress.ip_address(ip.strip()))
    return f"iptables -A INPUT -s {clean} -j DROP"


class Vaccinator:
    def __init__(
        self,
        *,
        exchange_dir: str,
        signatures_path: str = DEFAULT_SIGNATURES_PATH,
    ) -> None:
        self.exchange_dir = exchange_dir
        self._lock = asyncio.Lock()
        with open(signatures_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.specs: list[SignatureSpec] = []
        for item in raw:
            sig = item["signature"]
            if not validate_signature(sig):
                raise ValueError(f"Invalid signature in signatures.json: {sig!r}")
            self.specs.append(
                SignatureSpec(
                    id=item["id"],
                    attack=item["attack"],
                    label=item["label"],
                    detect_re=re.compile(item["detect_regex"], re.IGNORECASE),
                    signature=sig,
                    nginx_target=item.get("nginx_target", "request_uri"),
                )
            )
        self._by_sig: dict[str, SignatureSpec] = {s.signature: s for s in self.specs}

    def detect(self, text: str, ip: str | None = None) -> Detection | None:
        """Return a safe Detection if `text` matches a known attack pattern, else None."""
        if not text:
            return None
        for spec in self.specs:
            if spec.detect_re.search(text):
                target = "args" if spec.nginx_target == "args" else "request_uri"
                nginx_rule = f'if (${target} ~* "{spec.signature}") {{ return 403; }}'
                if not validate_nginx_rule(nginx_rule):
                    continue
                return Detection(
                    attack=spec.attack,
                    signature=spec.signature,
                    nginx_rule=nginx_rule,
                    iptables_rule=build_iptables_snippet(ip),
                    label=spec.label,
                )
        return None

    def matches_applied(self, text: str, applied_rules: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Check incoming payload (JSON/WS/URL) against currently APPLIED rules at the engine layer."""
        if not text or not applied_rules:
            return None
        encoded = quote(text, safe=":/=?&")
        for rule in applied_rules:
            sig = rule.get("signature", "")
            spec = self._by_sig.get(sig)
            if spec is not None and spec.detect_re.search(text):
                return rule
            # Fallback check against validated signature pattern on raw & percent-encoded forms
            if sig and validate_signature(sig):
                try:
                    rx = re.compile(sig, re.IGNORECASE)
                    if rx.search(text) or rx.search(encoded):
                        return rule
                except re.error:
                    continue
        return None

    def render_config(self, req_id: str, applied_rules: list[dict[str, Any]], extra_lines: list[str] | None = None) -> str:
        """Build a complete, grammar-valid `auto_vaccine.conf` candidate."""
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", req_id):
            raise ValueError("Invalid request id")
        lines = [f"# id: {req_id}", "# managed by the BearTrap vaccinator"]
        seen: set[str] = set()
        for rule in applied_rules:
            raw_rule = (rule.get("nginx_rule") or "").strip()
            for ln in raw_rule.splitlines():
                ln = ln.strip()
                if not ln or ln.startswith("#") or ln in seen:
                    continue
                if not validate_nginx_rule(ln):
                    raise ValueError(f"Refusing unsafe Nginx rule line: {ln!r}")
                seen.add(ln)
                lines.append(ln)
        for ln in extra_lines or ():
            ln = ln.strip()
            if not ln or ln in seen:
                continue
            if not validate_nginx_rule(ln):
                raise ValueError(f"Refusing unsafe Nginx rule line: {ln!r}")
            seen.add(ln)
            lines.append(ln)
        return "\n".join(lines) + "\n"

    async def apply_ruleset(
        self,
        applied_rules: list[dict[str, Any]],
        *,
        extra_lines: list[str] | None = None,
        timeout_s: float = 6.0,
    ) -> tuple[bool, str]:
        """Atomically write the complete rule set to `/exchange` and wait for `nginx-reloader` confirmation."""
        req_id = str(uuid.uuid4())
        try:
            content = self.render_config(req_id, applied_rules, extra_lines=extra_lines)
        except ValueError as exc:
            return False, str(exc)

        return await self.submit_raw_candidate(req_id, content, timeout_s=timeout_s)

    async def submit_raw_candidate(self, req_id: str, content: str, *, timeout_s: float = 6.0) -> tuple[bool, str]:
        """Write a candidate file to `/exchange` and poll `result.json` for `req_id`."""
        tmp_path = os.path.join(self.exchange_dir, "auto_vaccine.conf.tmp")
        new_path = os.path.join(self.exchange_dir, "auto_vaccine.conf.new")
        result_path = os.path.join(self.exchange_dir, "result.json")

        async with self._lock:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content)
            os.replace(tmp_path, new_path)

            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                await asyncio.sleep(0.15)
                try:
                    with open(result_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    continue
                if data.get("id") == req_id:
                    ok = data.get("status") == "applied"
                    return ok, str(data.get("message") or ("applied" if ok else "failed"))
            return False, "Timed out waiting for nginx-reloader sidecar"

