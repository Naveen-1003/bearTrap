"""WebSocket hub that pushes live events to the defender dashboard.

Broadcasting never waits on a defender socket: every client has a bounded queue drained by its own writer
task, so a slow or stalled dashboard cannot delay the attacker-facing request that produced the event. A client
whose queue overflows (or whose socket errors) is dropped and closed.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("beartrap.ws")

QUEUE_SIZE = 256
SEND_TIMEOUT_S = 5.0


class _Client:
    __slots__ = ("ws", "queue", "task")

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.task: asyncio.Task[None] | None = None


class DashboardHub:
    """Registry of connected /ws/dashboard clients (single event loop, so no lock is needed)."""

    def __init__(self) -> None:
        self._clients: dict[WebSocket, _Client] = {}

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def connect(self, ws: WebSocket) -> None:
        """Accept the socket (authentication must already have been checked by the caller)."""
        await ws.accept()
        client = _Client(ws)
        client.task = asyncio.create_task(self._writer(client))
        self._clients[ws] = client
        log.info("dashboard client connected (total=%d)", len(self._clients))

    async def disconnect(self, ws: WebSocket) -> None:
        client = self._clients.pop(ws, None)
        if client and client.task:
            client.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await client.task
        log.info("dashboard client disconnected (total=%d)", len(self._clients))

    async def _writer(self, client: _Client) -> None:
        try:
            while True:
                item = await client.queue.get()
                await asyncio.wait_for(client.ws.send_json(item), timeout=SEND_TIMEOUT_S)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Socket gone or too slow: forget the client and close it.
            self._clients.pop(client.ws, None)
            with contextlib.suppress(Exception):
                await client.ws.close(code=1013)

    async def broadcast(self, msg_type: str, session_id: str, payload: dict[str, Any]) -> None:
        """Queue {type, session_id, ts, payload} for every dashboard. Never blocks on the network."""
        if not self._clients:
            return
        envelope = {
            "type": msg_type,
            "session_id": session_id,
            "ts": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        for ws, client in list(self._clients.items()):
            try:
                client.queue.put_nowait(envelope)
            except asyncio.QueueFull:
                log.warning("dashboard client too slow, dropping it")
                self._clients.pop(ws, None)
                if client.task:
                    client.task.cancel()
                asyncio.create_task(self._close_quietly(ws))

    @staticmethod
    async def _close_quietly(ws: WebSocket) -> None:
        with contextlib.suppress(Exception):
            await ws.close(code=1013)
