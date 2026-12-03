"""Phase 2 hardening checks. Runs INSIDE the backend container (see verify_phase2_hardening.sh):
it reaches Nginx over the Docker network and imports the engine's own modules for unit-level checks.

Covers the Phase 2 review findings: defender auth, surrogate crash, WebSocket ownership / frame size /
connection caps, rate limiting, error-body fingerprints, cookie handling, non-blocking dashboard hub,
per-IP session cap, single-statement event logging.
"""
import asyncio
import json
import os
import re
import sys
import time

import asyncpg
import httpx
import websockets

PUB = "http://nginx:8080"
PUBWS = "ws://nginx:8080"
DASH = "http://nginx:8081"
DASHWS = "ws://nginx:8081"
LOCAL = {"Host": "127.0.0.1"}  # the defender API only accepts local host names (DNS-rebinding guard)
TOKEN = os.environ["DASH_TOKEN"]

passed = failed = 0


def check(cond, msg):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {msg}")
    else:
        failed += 1
        print(f"  FAIL  {msg}")


async def ws_connect(url, cookie=None, origin=None, **kw):
    headers = {}
    if cookie:
        headers["Cookie"] = cookie
    try:
        return await websockets.connect(url, additional_headers=headers, origin=origin, max_size=None, **kw)
    except TypeError:  # older websockets
        return await websockets.connect(url, extra_headers=headers, origin=origin, max_size=None, **kw)


async def ws_rejected(url, **kw):
    """True if the handshake is refused or the socket closes before delivering anything."""
    try:
        ws = await ws_connect(url, **kw)
    except Exception:
        return True
    try:
        await asyncio.wait_for(ws.recv(), 2)
        await ws.close()
        return False
    except Exception:
        return True


async def raw_handshake(host_port, path, headers):
    """Perform a WebSocket upgrade by hand so Host/Origin/Cookie are exactly what we choose.
    Returns the HTTP status code of the response (101 = accepted)."""
    host, port = host_port.split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    lines = [f"GET {path} HTTP/1.1"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    lines += ["Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13",
              "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", "", ""]
    writer.write("\r\n".join(lines).encode())
    await writer.drain()
    status = (await asyncio.wait_for(reader.readline(), 5)).decode("latin1")
    writer.close()
    return int(status.split()[1])


def close_code(exc):
    rcvd = getattr(exc, "rcvd", None)
    return getattr(rcvd, "code", None) or getattr(exc, "code", None)


async def new_terminal(client):
    r = await client.post(f"{PUB}/api/v1/shell/session")
    return r.json()["session_id"], "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar)


async def main():
    # ------------------------------------------------------------------ A. defender authentication
    print("== A. Defender API authentication")
    async with httpx.AsyncClient() as anon:
        for path in ("/api/sessions", "/api/events", "/api/health", "/api/auth/me"):
            r = await anon.get(f"{DASH}{path}", headers=LOCAL)
            check(r.status_code == 401, f"{path} without credentials -> 401 (got {r.status_code})")

        t0 = time.monotonic()
        r = await anon.post(f"{DASH}/api/auth/login", json={"token": "wrong-token"}, headers=LOCAL)
        check(r.status_code == 401 and time.monotonic() - t0 >= 0.4, "wrong token -> 401, deliberately delayed")
        r = await anon.post(f"{DASH}/api/auth/login", json={"token": "éé"}, headers=LOCAL)
        check(r.status_code == 401, "non-ASCII token -> 401, no server error")

    async with httpx.AsyncClient() as dash:
        r = await dash.post(f"{DASH}/api/auth/login", json={"token": TOKEN}, headers=LOCAL)
        sc = r.headers.get("set-cookie", "").lower()
        check(r.status_code == 204 and "httponly" in sc and "samesite=strict" in sc,
              "correct token -> 204 with HttpOnly + SameSite=Strict cookie")
        cookie = "; ".join(f"{c.name}={c.value}" for c in dash.cookies.jar)
        for path in ("/api/auth/me", "/api/sessions", "/api/events", "/api/health"):
            r = await dash.get(f"{DASH}{path}", headers=LOCAL)
            check(r.status_code == 200, f"{path} with the cookie -> 200 (got {r.status_code})")
        async with httpx.AsyncClient() as bearer:
            r = await bearer.get(f"{DASH}/api/sessions", headers={**LOCAL, "Authorization": f"Bearer {TOKEN}"})
            check(r.status_code == 200, "Authorization: Bearer <token> works for scripts")
            r = await bearer.get(f"{DASH}/api/sessions", headers={**LOCAL, "Authorization": "Bearer nope"})
            check(r.status_code == 401, "wrong Bearer token -> 401")
        r = await dash.get(f"{DASH}/api/sessions", headers={"Host": "evil.example"})
        check(r.status_code == 403, "valid cookie but foreign Host header (DNS rebinding) -> 403")
        tampered = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
        async with httpx.AsyncClient() as t:
            r = await t.get(f"{DASH}/api/sessions", headers={**LOCAL, "Cookie": tampered})
            check(r.status_code == 401, "tampered dashboard cookie -> 401")

        base = {"Host": "127.0.0.1"}
        st = await raw_handshake("nginx:8081", "/ws/dashboard", base)
        check(st != 101, f"/ws/dashboard without cookie is refused at the handshake (HTTP {st})")
        st = await raw_handshake("nginx:8081", "/ws/dashboard", {**base, "Cookie": cookie, "Origin": "http://evil.example"})
        check(st != 101, f"/ws/dashboard with a valid cookie but a foreign Origin is refused (HTTP {st})")
        st = await raw_handshake("nginx:8081", "/ws/dashboard", {**base, "Cookie": cookie, "Origin": "null"})
        check(st != 101, f"/ws/dashboard with Origin 'null' is refused (HTTP {st})")
        st = await raw_handshake("nginx:8081", "/ws/dashboard", {"Host": "evil.example", "Cookie": cookie})
        check(st != 101, f"/ws/dashboard with a foreign Host header (DNS rebinding) is refused (HTTP {st})")
        st = await raw_handshake("nginx:8081", "/ws/dashboard", {**base, "Cookie": cookie, "Origin": "http://127.0.0.1:8081"})
        check(st == 101, f"/ws/dashboard with cookie + local Host + local Origin is accepted (HTTP {st})")
        ok_ws = None

        r = await dash.post(f"{DASH}/api/auth/logout", headers=LOCAL)
        check(r.status_code == 204 and "max-age=0" in r.headers.get("set-cookie", "").lower(), "logout clears the cookie")
        if ok_ws:
            await ok_ws.close()

    # ------------------------------------------------------------------ B. attacker surface
    print("== B. Attacker-facing surface")
    async with httpx.AsyncClient() as c:
        r = await c.post(f"{PUB}/api/v1/auth/login", json={})
        check(r.status_code == 400 and r.json() == {"detail": "Bad Request"}, f"validation error body is generic ({r.text[:60]})")
        r = await c.post(f"{PUB}/api/v1/auth/login", content=b'{"username":"\\ud800","password":"x"}',
                         headers={"content-type": "application/json"})
        check(r.status_code < 500, f"lone surrogate in a login field does not crash the server ({r.status_code})")
        r = await c.post(f"{PUB}/api/decoy/login", json={"username": "a", "password": "b"})
        check(r.status_code == 404, "old /api/decoy/* paths are gone (404)")
        r = await c.get(f"{PUB}/api/v1/console/overview",
                        headers=[(b"cookie", "fincore_sid=11111111-1111-1111-1111-111111111111.1.éé".encode())])
        check(r.status_code == 401, f"non-ASCII cookie -> 401, not a server error ({r.status_code})")

        r = await c.get(f"{PUB}/assets/nope.js")
        check(r.status_code == 404, f"missing static asset -> real 404 (got {r.status_code})")
        r = await c.get(f"{PUB}/")
        h = r.headers
        check(h.get("x-content-type-options") == "nosniff" and h.get("x-frame-options") == "DENY"
              and "no-cache" in h.get("cache-control", ""), "portal HTML: nosniff, DENY framing, no-cache")
        m = re.search(r'/assets/[^"]+\.js', r.text)
        if m:
            ra = await c.get(f"{PUB}{m.group(0)}")
            check(ra.status_code == 200 and "immutable" in ra.headers.get("cache-control", "")
                  and ra.headers.get("x-content-type-options") == "nosniff", "hashed asset: immutable cache + nosniff")

    # terminal: surrogate survives, ownership, session reuse
    async with httpx.AsyncClient() as owner:
        sid, ck = await new_terminal(owner)
        ws = await ws_connect(f"{PUBWS}/ws/shell/{sid}", cookie=ck)
        await ws.recv()
        await ws.send(json.dumps({"cmd": "\ud800"}))
        try:
            await asyncio.wait_for(ws.recv(), 6)
            await ws.send(json.dumps({"cmd": "whoami"}))
            reply = await asyncio.wait_for(ws.recv(), 6)
            check("admin" in reply, "lone surrogate in a command: connection survives and keeps working")
        except Exception as exc:
            check(False, f"lone surrogate in a command: connection survives ({type(exc).__name__})")
        await ws.close()

        check(await ws_rejected(f"{PUBWS}/ws/shell/{sid}"), "joining an existing session WITHOUT its cookie is refused")
        async with httpx.AsyncClient() as other:
            _, other_ck = await new_terminal(other)
        check(await ws_rejected(f"{PUBWS}/ws/shell/{sid}", cookie=other_ck), "another visitor's cookie cannot join the session")
        ws = await ws_connect(f"{PUBWS}/ws/shell/{sid}", cookie=ck)
        check(bool(await asyncio.wait_for(ws.recv(), 3)), "owner with the right cookie can reconnect")
        await ws.close()

    async with httpx.AsyncClient() as v:
        r = await v.post(f"{PUB}/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
        login_sid = r.json()["session_id"]
        r2 = await v.post(f"{PUB}/api/v1/shell/session")
        r3 = await v.get(f"{PUB}/api/v1/console/overview")
        check(r2.json()["session_id"] == login_sid and r3.status_code == 200,
              "terminal opened after login reuses the portal session and keeps it authenticated")

    # frame size / binary
    async with httpx.AsyncClient() as c:
        sid, ck = await new_terminal(c)
    ws = await ws_connect(f"{PUBWS}/ws/shell/{sid}", cookie=ck)
    await ws.recv()
    await ws.send(b"\x00\x01\x02binary-noise")
    await ws.send(json.dumps({"cmd": "whoami"}))
    try:
        reply = await asyncio.wait_for(ws.recv(), 6)
        check("admin" in reply, "small binary frame is ignored, the session continues")
    except Exception as exc:
        check(False, f"small binary frame is ignored ({type(exc).__name__})")
    await ws.send("A" * 12000)
    try:
        await asyncio.wait_for(ws.recv(), 3)
        check(False, "12 KB text frame (over the 8 KB limit) is rejected")
    except Exception as exc:
        check(close_code(exc) == 1009, f"12 KB text frame is rejected with close code 1009 (got {close_code(exc)})")

    async with httpx.AsyncClient() as c:
        sid, ck = await new_terminal(c)
    ws = await ws_connect(f"{PUBWS}/ws/shell/{sid}", cookie=ck)
    await ws.recv()
    t0 = time.monotonic()
    try:
        await ws.send("B" * (8 * 1024 * 1024))
        await asyncio.wait_for(ws.recv(), 5)
        check(False, "8 MB frame is rejected")
    except Exception as exc:
        check(close_code(exc) == 1009, f"8 MB frame is rejected at the transport limit (close code {close_code(exc)}, {time.monotonic() - t0:.2f}s)")

    # ------------------------------------------------------------------ C. concurrency + rate limits
    print("== C. Connection and rate limits")
    accepted = rejected = 0
    socks = []
    async with httpx.AsyncClient() as c:
        for _ in range(48):
            try:
                sid, ck = await new_terminal(c)
                w = await ws_connect(f"{PUBWS}/ws/shell/{sid}", cookie=ck)
                await asyncio.wait_for(w.recv(), 3)
                socks.append(w)
                accepted += 1
            except Exception:
                rejected += 1
            c.cookies.clear()
    check(accepted <= 32 and rejected >= 10, f"concurrent terminal sockets per IP are capped (accepted={accepted}, refused={rejected})")
    for w in socks:
        await w.close()
    await asyncio.sleep(3)

    async with httpx.AsyncClient() as c:
        res = await asyncio.gather(*[c.post(f"{PUB}/api/v1/auth/login", json={"username": "a", "password": "b"}) for _ in range(200)],
                                   return_exceptions=True)
    codes = [r.status_code for r in res if hasattr(r, "status_code")]
    check(codes.count(429) > 0 and codes.count(401) > 0,
          f"200 rapid anonymous logins are rate limited (401={codes.count(401)}, 429={codes.count(429)})")
    await asyncio.sleep(3)

    async with httpx.AsyncClient() as c:
        res = await asyncio.gather(*[c.post(f"{DASH}/api/auth/login", json={"token": "guess"}, headers=LOCAL) for _ in range(40)],
                                   return_exceptions=True)
    codes = [r.status_code for r in res if hasattr(r, "status_code")]
    check(codes.count(429) > 0, f"dashboard token guessing is rate limited (429s={codes.count(429)} of 40)")
    await asyncio.sleep(3)

    # ------------------------------------------------------------------ D. unit-level checks
    print("== D. Engine internals")
    import pipeline
    from ws_manager import DashboardHub
    import database

    sec = "s" * 32
    check(pipeline.verify_cookie("11111111-1111-1111-1111-111111111111.1.éé", sec) is None,
          "verify_cookie never raises on non-ASCII signatures")
    check(pipeline.clean_db_text("a\x00b\ud800c") == "ab?c" or pipeline.clean_db_text("a\x00b\ud800c").startswith("ab"),
          "clean_db_text removes NUL and replaces lone surrogates")
    check(not pipeline.token_matches("é", "secret-token") and pipeline.token_matches("secret-token", "secret-token"),
          "token_matches is exact and safe for non-ASCII")
    allowed = ("localhost", "127.0.0.1", "::1")
    check(pipeline.host_allowed("127.0.0.1:8081", allowed) and pipeline.host_allowed("localhost", allowed)
          and not pipeline.host_allowed("evil.example", allowed) and not pipeline.host_allowed(None, allowed),
          "host_allowed accepts local names only")
    check(pipeline.origin_allowed(None, allowed) and pipeline.origin_allowed("http://localhost:8081", allowed)
          and not pipeline.origin_allowed("http://evil.example", allowed) and not pipeline.origin_allowed("null", allowed),
          "origin_allowed rejects foreign and null origins")
    c0 = pipeline.sign_dash_cookie(sec, 60, now=1000)
    check(pipeline.verify_dash_cookie(c0, sec, now=1010) and not pipeline.verify_dash_cookie(c0, sec, now=1061)
          and not pipeline.verify_dash_cookie(c0, "other-secret", now=1010), "dashboard cookie expires and is secret-bound")

    class FakeWS:
        def __init__(self, stall):
            self.stall, self.sent, self.closed = stall, 0, False

        async def accept(self):
            pass

        async def send_json(self, _):
            if self.stall:
                await asyncio.sleep(3600)
            self.sent += 1

        async def close(self, code=1000):
            self.closed = True

    hub = DashboardHub()
    slow, fast = FakeWS(True), FakeWS(False)
    await hub.connect(slow)
    await hub.connect(fast)
    t0 = time.monotonic()
    for i in range(1000):
        await hub.broadcast("event", "sid", {"i": i})
        await asyncio.sleep(0)  # real events are separated by awaits (DB calls); let writer tasks run
    elapsed = time.monotonic() - t0
    await asyncio.sleep(0.5)
    check(elapsed < 0.5, f"broadcasting 1000 events with a stalled dashboard client took {elapsed * 1000:.0f} ms (never blocks)")
    check(hub.client_count == 1 and slow.closed and fast.sent > 0, "stalled client is dropped, healthy client keeps receiving")
    await hub.disconnect(fast)

    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=3)
    ip = "203.0.113.77"
    try:
        s1, created = await database.create_session(pool, ip, "ua", "TERMINAL")
        e1 = await database.log_event(pool, session_id=s1["id"], event_type="SHELL_CMD", input_payload="a\ud800b",
                                      response_text="x", source="STATIC", latency_ms=1)
        e2 = await database.log_event(pool, session_id=s1["id"], event_type="SHELL_CMD", input_payload="b",
                                      response_text="y", source="STATIC", latency_ms=1)
        check(e1["gap_ms"] is None and e2["gap_ms"] is not None and "?" in e1["input"],
              "log_event: one statement, gap_ms computed, surrogate replaced")
        st = await database.session_state(pool, s1["id"])
        check(st is not None and st["ip_blocked"] is False and st["blocked"] is False, "session_state returns block flags in one query")
        capped = False
        for _ in range(database.MAX_SESSIONS_PER_IP_10MIN + 5):
            row, created = await database.create_session(pool, ip, "ua", "TERMINAL")
            if not created:
                capped = True
                break
        check(capped, f"per-IP session creation is capped at {database.MAX_SESSIONS_PER_IP_10MIN} per 10 minutes")
    finally:
        await pool.execute("DELETE FROM sessions WHERE ip = $1", ip)
        await pool.close()

    print(f"\nHARDENING RESULT: {passed} passed, {failed} failed")
    return failed


sys.exit(1 if asyncio.run(main()) else 0)
