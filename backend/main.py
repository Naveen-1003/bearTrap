"""BearTrap Decoy Engine - surfaces, session/event logging, WS terminal and the authenticated defender feed."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import database
import pipeline
from config import load_settings
from middleware import sysinfo
from middleware.dungeon_master import DungeonMaster, attacker_key_for
from middleware.llm_adapter import build_router
from middleware.vfs import Seed
from ws_manager import DashboardHub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("beartrap.engine")

settings = load_settings()

MAX_WS_FRAME_CHARS = 8192
MAX_COMMANDS_PER_CONNECTION = 5000
DECOY_COOKIE_MAX_AGE_S = 7 * 24 * 3600


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await database.init_pool(settings.database_url)
    app.state.hub = DashboardHub()
    router = build_router(
        provider=settings.llm_provider, fallback=settings.llm_fallback,
        ollama_url=settings.ollama_url, ollama_model=settings.ollama_model,
        gemini_api_key=settings.gemini_api_key, gemini_model=settings.gemini_model,
        ollama_timeout_s=settings.ollama_timeout_s, gemini_timeout_s=settings.gemini_timeout_s,
    )
    app.state.router = router
    app.state.dm = DungeonMaster(
        pool=app.state.pool, seed=Seed.load(settings.fs_seed_path), ghost=sysinfo.GhostData(settings.ghost_dir),
        router=router, llm_calls_per_session=settings.llm_calls_per_session,
    )
    app.state.warmup = asyncio.create_task(_warmup_llm(router))
    log.info("engine started (llm=%s+%s, demo_mode=%s)", settings.llm_provider, settings.llm_fallback, settings.demo_mode)
    if settings.demo_mode:
        log.warning("DEMO_MODE is ON: X-Demo-Client-IP is trusted. Never enable it on an exposed deployment.")
    try:
        yield
    finally:
        app.state.warmup.cancel()
        await router.aclose()
        await app.state.pool.close()


async def _warmup_llm(router: Any) -> None:
    """Load the local model into memory in the background so the first attacker command is not slow."""
    slot = getattr(router, "_primary", None)
    adapter = getattr(slot, "adapter", None)
    if adapter is not None and hasattr(adapter, "warmup"):
        try:
            await adapter.warmup()
        except Exception:  # never block start-up on the LLM
            log.warning("llm warm-up failed")


# Interactive docs / OpenAPI schema are disabled: they would advertise the API surface.
app = FastAPI(
    title="BearTrap Decoy Engine",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def _validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
    """Generic 400 instead of FastAPI/pydantic's verbose 422 body (which would fingerprint the framework)."""
    return JSONResponse({"detail": "Bad Request"}, status_code=400)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=256)
    password: str = Field(..., min_length=0, max_length=256)


class TokenLogin(BaseModel):
    token: str = Field(..., min_length=1, max_length=256)


@app.get("/healthz")
async def liveness() -> dict[str, str]:
    """Process liveness only (used by the Docker healthcheck). Does not touch dependencies."""
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Defender authentication (dashboard). Applies to every defender route below.
# ---------------------------------------------------------------------------


def _defender_request_ok(headers: Any) -> bool:
    """Host (DNS-rebinding guard) and Origin (cross-site guard) checks shared by HTTP and WebSocket routes."""
    return pipeline.host_allowed(headers.get("host"), settings.dash_allowed_hosts) and pipeline.origin_allowed(
        headers.get("origin"), settings.dash_allowed_hosts
    )


def _defender_authenticated(headers: Any, cookies: Any) -> bool:
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer ") and pipeline.token_matches(auth[7:].strip(), settings.dash_token):
        return True
    return pipeline.verify_dash_cookie(cookies.get(pipeline.DASH_COOKIE_NAME), settings.cookie_secret)


def require_defender(request: Request) -> None:
    if not _defender_request_ok(request.headers):
        raise HTTPException(status_code=403, detail="Forbidden")
    if not _defender_authenticated(request.headers, request.cookies):
        raise HTTPException(status_code=401, detail="Not authenticated")


@app.post("/api/auth/login")
async def auth_login(body: TokenLogin, request: Request) -> Response:
    if not _defender_request_ok(request.headers):
        raise HTTPException(status_code=403, detail="Forbidden")
    if not pipeline.token_matches(body.token, settings.dash_token):
        await asyncio.sleep(0.5)  # slows online guessing; nginx also rate-limits this route
        raise HTTPException(status_code=401, detail="Not authenticated")
    res = Response(status_code=204)
    res.set_cookie(
        key=pipeline.DASH_COOKIE_NAME,
        value=pipeline.sign_dash_cookie(settings.cookie_secret, settings.dash_cookie_ttl_s),
        max_age=settings.dash_cookie_ttl_s,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return res


@app.post("/api/auth/logout")
async def auth_logout(request: Request) -> Response:
    if not _defender_request_ok(request.headers):
        raise HTTPException(status_code=403, detail="Forbidden")
    res = Response(status_code=204)
    res.delete_cookie(key=pipeline.DASH_COOKIE_NAME, path="/")
    return res


@app.get("/api/auth/me", dependencies=[Depends(require_defender)])
async def auth_me() -> dict[str, bool]:
    return {"ok": True}


# ---------------------------------------------------------------------------
# Health (defender only)
# ---------------------------------------------------------------------------


async def _check_database() -> dict[str, Any]:
    try:
        return await database.check_schema(app.state.pool)
    except Exception as exc:  # report, never crash the health endpoint
        return {"ok": False, "error": type(exc).__name__}


def _check_ghost() -> dict[str, Any]:
    """Decoy liveness = Ghost Admin heartbeat, read from the read-only shared volume (the decoy has no network)."""
    path = os.path.join(settings.ghost_dir, "heartbeat.log")
    try:
        age = time.time() - os.stat(path).st_mtime
    except OSError as exc:
        return {"ok": False, "error": type(exc).__name__}
    return {"ok": age <= settings.ghost_max_age_s, "age_s": round(age, 1)}


def _check_volumes() -> dict[str, bool]:
    """Ghost volume must be mounted read-only for the engine; exchange volume must be writable."""
    try:
        ghost_ro = bool(os.statvfs(settings.ghost_dir).f_flag & os.ST_RDONLY)
    except OSError:
        ghost_ro = False
    return {
        "ghost_readonly": ghost_ro,
        "exchange_writable": os.access(settings.exchange_dir, os.W_OK),
    }


@app.get("/api/health", dependencies=[Depends(require_defender)])
async def health() -> JSONResponse:
    """Aggregate dependency health. Defender-side only (not routed on the attacker-facing port)."""
    database_status = await _check_database()
    ghost_status = _check_ghost()
    volumes = _check_volumes()
    ok = (
        database_status["ok"]
        and ghost_status["ok"]
        and volumes["ghost_readonly"]
        and volumes["exchange_writable"]
    )
    body = {
        "status": "ok" if ok else "degraded",
        "database": database_status,
        "ghost": ghost_status,
        "volumes": volumes,
        "llm": {
            "provider": settings.llm_provider,
            "fallback": settings.llm_fallback,
            "configured": settings.llm_configured,
            "up": await app.state.router.probe(),
            "status": app.state.router.status(),
        },
    }
    return JSONResponse(body, status_code=200 if ok else 503)


# ---------------------------------------------------------------------------
# Attacker-facing routes (exposed via nginx/conf.d/decoy.conf). Paths deliberately look like an ordinary app.
# ---------------------------------------------------------------------------


def _set_decoy_cookie(res: Response, session_id: str, *, authenticated: bool) -> None:
    res.set_cookie(
        key=pipeline.DECOY_COOKIE_NAME,
        value=pipeline.sign_cookie(session_id, settings.cookie_secret, authenticated=authenticated),
        max_age=DECOY_COOKIE_MAX_AGE_S,
        httponly=True,
        samesite="lax",
        path="/",
    )


async def _new_session(ip: str, ua: str, surface: str) -> tuple[dict[str, Any], bool]:
    """New session whose attacker world is derived from its own id (the signed cookie carries that id)."""
    sid = str(uuid.uuid4())
    return await database.create_session(
        app.state.pool, ip, ua, surface, session_id=sid, attacker_key=attacker_key_for(sid, ip, ua)
    )


async def _resolve_or_create_portal_session(request: Request, ip: str) -> tuple[dict[str, Any], bool]:
    ua = request.headers.get("user-agent", "")
    parsed = pipeline.verify_cookie(
        request.cookies.get(pipeline.DECOY_COOKIE_NAME),
        settings.cookie_secret,
    )
    if parsed:
        cookie_sid, _ = parsed
        existing = await database.get_session(app.state.pool, cookie_sid)
        if existing:
            return existing, False
    return await _new_session(ip, ua, "ADMIN_PORTAL")


@app.post("/api/v1/auth/login")
async def portal_login(body: LoginRequest, request: Request) -> JSONResponse:
    t0 = time.monotonic()
    ip = pipeline.extract_client_ip(
        request.headers,
        request.client.host if request.client else None,
        demo_mode=settings.demo_mode,
    )
    if await database.is_ip_blocked(app.state.pool, ip):
        return JSONResponse({"ok": False, "detail": "Access denied"}, status_code=403)

    session, created = await _resolve_or_create_portal_session(request, ip)
    if session["blocked"]:
        return JSONResponse({"ok": False, "detail": "Access denied"}, status_code=403)
    if created:
        await app.state.hub.broadcast("session_created", session["id"], session)

    username_clean = pipeline.clean_db_text(body.username, 256)
    password_clean = pipeline.clean_db_text(body.password, 256)
    accepted = pipeline.is_decoy_auth_accepted(username_clean, password_clean)
    input_summary = f"POST /api/v1/auth/login user={username_clean} pass={password_clean}"
    resp_summary = "200 OK - Authenticated" if accepted else "401 Unauthorized - Invalid credentials"

    await pipeline.record_and_broadcast(
        app.state.pool,
        app.state.hub,
        session,
        event_type="LOGIN_ATTEMPT",
        input_payload=input_summary,
        response_text=resp_summary,
        source="STATIC",
        started_monotonic=t0,
    )

    if not accepted:
        res: JSONResponse = JSONResponse(
            {"ok": False, "detail": "Invalid username or password"},
            status_code=401,
        )
    else:
        res = JSONResponse({"ok": True, "session_id": session["id"], "username": username_clean.strip()})
    _set_decoy_cookie(res, session["id"], authenticated=accepted)
    return res


@app.post("/api/v1/auth/logout")
async def portal_logout() -> JSONResponse:
    res = JSONResponse({"ok": True})
    res.delete_cookie(key=pipeline.DECOY_COOKIE_NAME, path="/")
    return res


@app.get("/api/v1/console/overview")
async def portal_overview(request: Request) -> JSONResponse:
    t0 = time.monotonic()
    parsed = pipeline.verify_cookie(
        request.cookies.get(pipeline.DECOY_COOKIE_NAME),
        settings.cookie_secret,
    )
    if not parsed or not parsed[1]:
        raise HTTPException(status_code=401, detail="Authentication required")

    sid = parsed[0]
    session = await database.get_session(app.state.pool, sid)
    if not session or session["blocked"]:
        raise HTTPException(status_code=401, detail="Session expired or revoked")

    payload = {"session_id": sid, **pipeline.DECOY_DASHBOARD_PAYLOAD}
    await pipeline.record_and_broadcast(
        app.state.pool,
        app.state.hub,
        session,
        event_type="HTTP_PROBE",
        input_payload="GET /api/v1/console/overview",
        response_text="200 OK - Internal console metadata served",
        source="STATIC",
        started_monotonic=t0,
    )
    return JSONResponse(payload)


@app.post("/api/v1/shell/session")
async def create_terminal_session(request: Request) -> JSONResponse:
    """Create (or continue) the visitor's session and bind it to the signed cookie.

    A visitor who already has a valid session cookie keeps that session (and its authenticated flag), so the
    terminal opened from the console belongs to the same session. The cookie is what authorises the terminal
    WebSocket: knowing a session id is not enough.
    """
    ip = pipeline.extract_client_ip(
        request.headers,
        request.client.host if request.client else None,
        demo_mode=settings.demo_mode,
    )
    if await database.is_ip_blocked(app.state.pool, ip):
        raise HTTPException(status_code=403, detail="Access denied")

    parsed = pipeline.verify_cookie(
        request.cookies.get(pipeline.DECOY_COOKIE_NAME),
        settings.cookie_secret,
    )
    session: dict[str, Any] | None = None
    created = False
    authenticated = False
    if parsed:
        existing = await database.get_session(app.state.pool, parsed[0])
        if existing and not existing["blocked"]:
            session, authenticated = existing, parsed[1]
    if session is None:
        ua = request.headers.get("user-agent", "")
        session, created = await _new_session(ip, ua, "TERMINAL")
        if created:
            await app.state.hub.broadcast("session_created", session["id"], session)

    res = JSONResponse({"session_id": session["id"]})
    _set_decoy_cookie(res, session["id"], authenticated=authenticated)
    return res


@app.websocket("/ws/shell/{session_id}")
async def ws_terminal(websocket: WebSocket, session_id: str) -> None:
    try:
        sid = str(uuid.UUID(session_id))
    except ValueError:
        await websocket.close(code=1008)
        return

    ip = pipeline.extract_client_ip(
        websocket.headers,
        websocket.client.host if websocket.client else None,
        demo_mode=settings.demo_mode,
    )
    if await database.is_ip_blocked(app.state.pool, ip):
        await websocket.close(code=1008)
        return

    parsed_cookie = pipeline.verify_cookie(
        websocket.cookies.get(pipeline.DECOY_COOKIE_NAME),
        settings.cookie_secret,
    )
    cookie_matches = bool(parsed_cookie and parsed_cookie[0] == sid)

    existing = await database.session_state(app.state.pool, sid)
    if existing:
        # Joining an existing session requires the signed cookie issued for it. The client IP is NOT enough:
        # behind Docker/NAT many visitors share one address.
        if existing["blocked"] or existing["ip_blocked"] or not cookie_matches:
            await websocket.close(code=1008)
            return
        session, created = existing, False
        if not session.get("attacker_key"):
            session["attacker_key"] = attacker_key_for(sid, ip, websocket.headers.get("user-agent", ""))
            await database.attach_session_world(app.state.pool, sid, session["attacker_key"])
    else:
        ua = websocket.headers.get("user-agent", "")
        session, created = await database.create_session(
            app.state.pool, ip, ua, "TERMINAL", session_id=sid, attacker_key=attacker_key_for(None, ip, ua)
        )
        if session["id"] != sid:  # per-IP session cap reached: refuse instead of attaching to another session
            await websocket.close(code=1013)
            return

    await websocket.accept()
    if created:
        await app.state.hub.broadcast("session_created", session["id"], session)

    dm: DungeonMaster = app.state.dm
    shell = None
    try:
        shell, visit = await dm.open_shell(session, session["attacker_key"], ip=ip)
        if visit["returning"]:
            await app.state.hub.broadcast("returning_visitor", sid, {"visits": visit["visits"], "ip": ip})
        await websocket.send_text(dm.banner(shell).replace("\r\n", "\n").replace("\n", "\r\n") + shell.prompt)
        handled = 0

        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return

            raw = message.get("text")
            if raw is None:  # binary frames are ignored (bounded), never decoded
                if len(message.get("bytes") or b"") > MAX_WS_FRAME_CHARS:
                    await websocket.close(code=1009)
                    return
                continue
            if len(raw) > MAX_WS_FRAME_CHARS:
                await websocket.close(code=1009)
                return

            handled += 1
            if handled > MAX_COMMANDS_PER_CONNECTION:
                await websocket.close(code=1008)
                return

            # Re-check block status on every command (the defender may block while the socket is open).
            current = await database.session_state(app.state.pool, sid)
            if not current or current["blocked"] or current["ip_blocked"]:
                await websocket.send_text("\r\nSession terminated by administrator.\r\n")
                await websocket.close(code=1008)
                return
            current["attacker_key"] = session["attacker_key"]
            shell.session = current

            t0 = time.monotonic()
            cmd = raw
            if raw.lstrip().startswith("{"):
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and "cmd" in parsed:
                        val = parsed["cmd"]
                        cmd = "" if val is None else str(val)
                except json.JSONDecodeError:
                    pass

            cmd_clean = pipeline.clean_db_text(cmd.rstrip("\r\n"), 4096)
            if not cmd_clean.strip() and shell.pending is None:
                await websocket.send_text(shell.prompt)
                continue

            reply = await dm.run_line(shell, cmd_clean, defer_delay=True)
            event = await pipeline.record_and_broadcast(
                app.state.pool,
                app.state.hub,
                current,
                event_type="SHELL_CMD",
                input_payload=cmd_clean,
                response_text=reply.body.replace("\r\n", "\n").strip() or "(no output)",
                source=reply.source,
                started_monotonic=t0,
                command_class=reply.command_class,
                delay_ms=reply.delay_ms,
                latency_ms=reply.latency_ms,
            )
            for kind in ("persistence", "cred_use"):
                if kind in reply.notes:
                    await pipeline.record_and_broadcast(
                        app.state.pool, app.state.hub, current,
                        event_type="PERSISTENCE" if kind == "persistence" else "CRED_USE",
                        input_payload=cmd_clean, response_text="", source="STATIC", started_monotonic=t0,
                        command_class=reply.command_class, delay_ms=0, latency_ms=0,
                    )
            for m in reply.milestones:
                await app.state.hub.broadcast("milestone", sid, {**m, "ip": current["ip"], "event_id": event["id"]})

            if reply.sleep_s > 0:
                await asyncio.sleep(reply.sleep_s)  # the tarpit: the attacker waits, the defender already saw the command
            await websocket.send_text(reply.output)
            if reply.close:
                await websocket.close(code=1000)
                return
    except WebSocketDisconnect:
        return
    except Exception:
        # One bad frame or a transient DB error must not leak a stack trace to the attacker or the log flood.
        log.exception("terminal websocket error (session %s)", sid)
        with contextlib.suppress(Exception):
            await websocket.close(code=1011)
    finally:
        if shell is not None:
            dm.close_shell(shell)


# ---------------------------------------------------------------------------
# Defender-facing routes (exposed ONLY via nginx/conf.d/dashboard.conf on 127.0.0.1:8081). All authenticated.
# ---------------------------------------------------------------------------


@app.get("/api/sessions", dependencies=[Depends(require_defender)])
async def api_sessions(
    limit: int = Query(50, ge=1, le=200),
    actor: str | None = Query(None),
    blocked: bool | None = Query(None),
) -> dict[str, Any]:
    rows = await database.list_sessions(app.state.pool, limit=limit, actor=actor, blocked=blocked)
    return {"sessions": rows}


@app.get("/api/events", dependencies=[Depends(require_defender)])
async def api_events(
    limit: int = Query(100, ge=1, le=500),
    session_id: str | None = Query(None),
) -> dict[str, Any]:
    if session_id is not None:
        try:
            session_id = str(uuid.UUID(session_id))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid session_id") from exc
    rows = await database.list_recent_events(app.state.pool, limit=limit, session_id=session_id)
    return {"events": rows}


@app.get("/api/milestones", dependencies=[Depends(require_defender)])
async def api_milestones(limit: int = Query(500, ge=1, le=1000)) -> dict[str, Any]:
    return {"milestones": await database.list_milestones(app.state.pool, limit=limit)}


@app.websocket("/ws/dashboard")
async def ws_dashboard(websocket: WebSocket) -> None:
    # Checked BEFORE accept(): a rejected handshake never opens, so nothing can be read.
    if not _defender_request_ok(websocket.headers) or not _defender_authenticated(
        websocket.headers, websocket.cookies
    ):
        await websocket.close(code=1008)
        return
    await app.state.hub.connect(websocket)
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
    except Exception:
        pass
    finally:
        await app.state.hub.disconnect(websocket)
