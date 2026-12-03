"""PostgreSQL access (asyncpg). Schema lives in db/init/*.sql; this module connects, checks, and queries it."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime
from typing import Any

import asyncpg

log = logging.getLogger("beartrap.db")

MAX_SESSIONS_PER_IP_10MIN = 300

EXPECTED_TABLES = frozenset(
    {"world_state", "sessions", "events", "milestones", "canaries", "rules"}
)


def _serialize_row(record: asyncpg.Record) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in dict(record).items():
        if isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


async def init_pool(dsn: str, attempts: int = 30, delay_s: float = 1.0) -> asyncpg.Pool:
    """Create the connection pool, retrying while Postgres is still starting."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return await asyncpg.create_pool(dsn, min_size=2, max_size=20, command_timeout=10)
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            last_error = exc
            log.warning("database not ready (attempt %d/%d): %s", attempt, attempts, exc)
            await asyncio.sleep(delay_s)
    raise RuntimeError(f"could not connect to the database after {attempts} attempts") from last_error


async def check_schema(pool: asyncpg.Pool) -> dict[str, Any]:
    """Return {'ok': bool, 'missing': [...]} comparing the live schema with EXPECTED_TABLES."""
    rows = await pool.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    )
    present = {r["table_name"] for r in rows}
    missing = sorted(EXPECTED_TABLES - present)
    return {"ok": not missing, "missing": missing}


async def get_session(pool: asyncpg.Pool, session_id: str) -> dict[str, Any] | None:
    row = await pool.fetchrow(
        """
        SELECT id, attacker_key, ip, user_agent, surface, actor, depth, blocked, verdict, started_at, last_active_at
        FROM sessions
        WHERE id = $1::uuid
        """,
        session_id,
    )
    return _serialize_row(row) if row else None


async def session_state(pool: asyncpg.Pool, session_id: str) -> dict[str, Any] | None:
    """Session row plus `ip_blocked` (another session from the same IP is blocked), in ONE query.

    Used on the terminal hot path instead of get_session + is_ip_blocked (two round trips per command).
    """
    row = await pool.fetchrow(
        """
        SELECT s.id, s.attacker_key, s.ip, s.user_agent, s.surface, s.actor, s.depth, s.blocked, s.verdict,
               s.started_at, s.last_active_at,
               EXISTS(SELECT 1 FROM sessions b WHERE b.ip = s.ip AND b.blocked) AS ip_blocked
        FROM sessions s
        WHERE s.id = $1::uuid
        """,
        session_id,
    )
    return _serialize_row(row) if row else None


def _clean_text(value: str | None, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    # Drop NUL bytes and replace lone surrogates: PostgreSQL / asyncpg reject both.
    cleaned = value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    return cleaned[:max_len] if max_len is not None else cleaned


async def create_session(
    pool: asyncpg.Pool,
    ip: str,
    user_agent: str,
    surface: str,
    session_id: str | None = None,
    attacker_key: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Insert a session (or fetch existing if session_id already exists). Returns (row, created)."""
    sid = session_id or str(uuid.uuid4())
    ua_clean = _clean_text(user_agent, 512) if user_agent else None

    # Anti-flood: a single IP cannot create unlimited session rows. Past the cap, reuse its latest session.
    if session_id is None or await get_session(pool, sid) is None:
        recent = await pool.fetchval(
            "SELECT COUNT(*) FROM sessions WHERE ip = $1 AND started_at > now() - interval '10 minutes'",
            ip[:45],
        )
        if recent >= MAX_SESSIONS_PER_IP_10MIN:
            latest = await pool.fetchrow(
                """
                SELECT id, attacker_key, ip, user_agent, surface, actor, depth, blocked, verdict, started_at, last_active_at
                FROM sessions WHERE ip = $1 ORDER BY started_at DESC LIMIT 1
                """,
                ip[:45],
            )
            if latest:
                return _serialize_row(latest), False

    if attacker_key:
        await ensure_world(pool, attacker_key)
    row = await pool.fetchrow(
        """
        INSERT INTO sessions (id, ip, user_agent, surface, attacker_key)
        VALUES ($1::uuid, $2, $3, $4, $5)
        ON CONFLICT (id) DO NOTHING
        RETURNING id, attacker_key, ip, user_agent, surface, actor, depth, blocked, verdict, started_at, last_active_at
        """,
        sid,
        ip[:45],
        ua_clean,
        surface,
        attacker_key,
    )
    if row:
        return _serialize_row(row), True

    existing = await get_session(pool, sid)
    if existing is None:
        raise RuntimeError(f"failed to load or create session {sid}")
    return existing, False


async def is_ip_blocked(pool: asyncpg.Pool, ip: str) -> bool:
    val = await pool.fetchval(
        "SELECT EXISTS(SELECT 1 FROM sessions WHERE ip = $1 AND blocked = TRUE)",
        ip[:45],
    )
    return bool(val)


async def log_event(
    pool: asyncpg.Pool,
    *,
    session_id: str,
    event_type: str,
    input_payload: str,
    response_text: str | None,
    source: str | None,
    latency_ms: int,
    mitre_id: str | None = None,
    mitre_name: str | None = None,
    command_class: str | None = None,
    delay_ms: int | None = None,
) -> dict[str, Any]:
    """Persist an event, compute gap_ms from the session's previous event, and touch last_active_at.

    One statement (data-modifying CTEs) = one round trip and one pooled connection held for the shortest time.
    """
    row = await pool.fetchrow(
        """
        WITH prev AS (
            SELECT GREATEST(0, ROUND(EXTRACT(EPOCH FROM (now() - created_at)) * 1000))::int AS gap
            FROM events
            WHERE session_id = $1::uuid
            ORDER BY id DESC
            LIMIT 1
        ), ins AS (
            INSERT INTO events (
                session_id, type, input, response, source, latency_ms, mitre_id, mitre_name, gap_ms,
                command_class, delay_ms
            )
            VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, (SELECT gap FROM prev), $9, $10)
            RETURNING id, session_id, type, input, response, source, command_class, latency_ms, delay_ms,
                      mitre_id, mitre_name, gap_ms, created_at
        ), upd AS (
            UPDATE sessions SET last_active_at = now() WHERE id = $1::uuid
        )
        SELECT * FROM ins
        """,
        session_id,
        event_type,
        _clean_text(input_payload, 4096) or "",
        _clean_text(response_text, 8192),
        source,
        latency_ms,
        mitre_id,
        mitre_name,
        command_class,
        delay_ms,
    )
    return _serialize_row(row)


async def list_sessions(
    pool: asyncpg.Pool,
    *,
    limit: int = 50,
    actor: str | None = None,
    blocked: bool | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if actor:
        params.append(actor)
        clauses.append(f"s.actor = ${len(params)}")
    if blocked is not None:
        params.append(blocked)
        clauses.append(f"s.blocked = ${len(params)}")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(limit, 200)))
    query = f"""
        SELECT s.id, s.ip, s.user_agent, s.surface, s.actor, s.depth, s.blocked, s.verdict,
               s.started_at, s.last_active_at,
               COUNT(e.id)::int AS event_count
        FROM sessions s
        LEFT JOIN events e ON e.session_id = s.id
        {where}
        GROUP BY s.id
        ORDER BY s.last_active_at DESC
        LIMIT ${len(params)}
    """
    rows = await pool.fetch(query, *params)
    return [_serialize_row(r) for r in rows]


async def list_recent_events(
    pool: asyncpg.Pool,
    *,
    limit: int = 100,
    session_id: str | None = None,
) -> list[dict[str, Any]]:
    params: list[Any] = []
    where = ""
    if session_id:
        params.append(session_id)
        where = "WHERE e.session_id = $1::uuid"
    params.append(max(1, min(limit, 500)))
    query = f"""
        SELECT e.id, e.session_id, e.type, e.input, e.response, e.source, e.command_class, e.latency_ms, e.delay_ms,
               e.mitre_id, e.mitre_name, e.gap_ms, e.created_at,
               s.ip, s.surface, s.actor, s.depth, s.blocked
        FROM events e
        JOIN sessions s ON s.id = e.session_id
        {where}
        ORDER BY e.id DESC
        LIMIT ${len(params)}
    """
    rows = await pool.fetch(query, *params)
    return [_serialize_row(r) for r in rows]


# ---------------------------------------------------------------------------
# Attacker world (persistent fake filesystem delta) and milestones
# ---------------------------------------------------------------------------


async def ensure_world(pool: asyncpg.Pool, attacker_key: str) -> None:
    """Create the attacker's world row if it does not exist yet (idempotent)."""
    await pool.execute(
        "INSERT INTO world_state (attacker_key) VALUES ($1) ON CONFLICT (attacker_key) DO NOTHING",
        attacker_key[:64],
    )


async def attach_session_world(pool: asyncpg.Pool, session_id: str, attacker_key: str) -> None:
    """Link a session that predates the world feature (attacker_key IS NULL) to an attacker's world."""
    await ensure_world(pool, attacker_key)
    await pool.execute(
        "UPDATE sessions SET attacker_key = $2 WHERE id = $1::uuid AND attacker_key IS NULL",
        session_id,
        attacker_key[:64],
    )


async def load_world(pool: asyncpg.Pool, attacker_key: str) -> dict[str, Any]:
    """Return {'files': dict, 'records': dict, 'visits': int}; an empty world if the row is missing."""
    row = await pool.fetchrow(
        "SELECT files, records, visits FROM world_state WHERE attacker_key = $1",
        attacker_key[:64],
    )
    if row is None:
        return {"files": {}, "records": {}, "visits": 1}

    def _load(raw: Any) -> dict[str, Any]:
        if isinstance(raw, (bytes, str)):
            try:
                val = json.loads(raw)
            except ValueError:
                return {}
            return val if isinstance(val, dict) else {}
        return dict(raw) if isinstance(raw, dict) else {}

    return {"files": _load(row["files"]), "records": _load(row["records"]), "visits": int(row["visits"])}


async def save_world(pool: asyncpg.Pool, attacker_key: str, files: dict[str, Any], records: dict[str, Any]) -> None:
    await pool.execute(
        """
        UPDATE world_state
        SET files = $2::jsonb, records = $3::jsonb, updated_at = now(), last_seen_at = now()
        WHERE attacker_key = $1
        """,
        attacker_key[:64],
        json.dumps(files, separators=(",", ":")),
        json.dumps(records, separators=(",", ":")),
    )


async def bump_visit(pool: asyncpg.Pool, attacker_key: str) -> int:
    """A returning visitor starts a new visit: increment and return the visit counter."""
    val = await pool.fetchval(
        "UPDATE world_state SET visits = visits + 1, last_seen_at = now() WHERE attacker_key = $1 RETURNING visits",
        attacker_key[:64],
    )
    return int(val) if val is not None else 1


async def record_milestone(
    pool: asyncpg.Pool,
    session_id: str,
    kind: str,
    detail: str,
    points: int,
) -> dict[str, Any] | None:
    """Record a real achievement once (unique per session/kind/detail) and raise sessions.depth.

    Returns {'kind','detail','points','depth'} when it was new, None when it was already counted.
    """
    row = await pool.fetchrow(
        """
        WITH ins AS (
            INSERT INTO milestones (session_id, kind, detail, points)
            VALUES ($1::uuid, $2, $3, $4)
            ON CONFLICT (session_id, kind, detail) DO NOTHING
            RETURNING points
        )
        UPDATE sessions
        SET depth = depth + (SELECT points FROM ins)
        WHERE id = $1::uuid AND EXISTS (SELECT 1 FROM ins)
        RETURNING depth
        """,
        session_id,
        kind[:30],
        (_clean_text(detail, 200) or ""),
        int(points),
    )
    if row is None:
        return None
    return {"kind": kind, "detail": detail, "points": int(points), "depth": int(row["depth"])}


async def list_milestones(pool: asyncpg.Pool, *, limit: int = 500) -> list[dict[str, Any]]:
    """Recent milestones (newest first) so the dashboard can rebuild each attacker's progress after a reload."""
    rows = await pool.fetch(
        """
        SELECT m.session_id, m.kind, m.detail, m.points, m.created_at
        FROM milestones m
        ORDER BY m.id DESC
        LIMIT $1
        """,
        max(1, min(limit, 1000)),
    )
    return [{**dict(r), "session_id": str(r["session_id"])} for r in rows]
