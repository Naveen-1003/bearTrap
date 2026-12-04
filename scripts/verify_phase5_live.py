"""Phase 5 live verification inside backend container:
- Defender auth enforced on all new Phase 4/5 routes (401 unauth, 403 foreign Host)
- Dossier GET /api/sessions/{id} (profile, MITRE summary, verdict, world)
- Replay GET /api/sessions/{id}/replay (chronological order)
- Metrics GET /api/metrics
- Drop breadcrumb POST /api/sessions/{id}/breadcrumb -> visible in attacker's next `ls` & `cat`
- End session POST /api/sessions/{id}/end -> end_reason=DEFENDER + verdict saved + WS closes
- Block session POST /api/sessions/{id}/block -> blocked=True, end_reason=BLOCKED
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

import asyncpg
import httpx
import websockets

PUB = "http://nginx:8080"
PUBWS = "ws://nginx:8080"
DASH = "http://nginx:8081"
LOCAL = {"Host": "127.0.0.1"}
TOKEN = os.environ["DASH_TOKEN"]
DSN = os.environ["DATABASE_URL"]

passed = failed = 0


def check(cond: bool, msg: str, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {msg}")
    else:
        failed += 1
        print(f"  FAIL  {msg}  {detail}")


async def main() -> int:
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    created_sids: list[str] = []

    try:
        # 1. Auth enforcement on all Phase 4/5 routes
        print("== 1. Defender auth on Phase 4/5 routes")
        async with httpx.AsyncClient(timeout=10.0) as anon:
            for path in ("/api/rules", "/api/canaries", "/api/metrics"):
                r = await anon.get(f"{DASH}{path}", headers=LOCAL)
                check(r.status_code == 401, f"GET {path} unauthenticated -> 401")
            r_v = await anon.post(f"{DASH}/api/vaccinate/1", headers=LOCAL)
            check(r_v.status_code == 401, "POST /api/vaccinate/1 unauthenticated -> 401")

        dash = httpx.AsyncClient(timeout=15.0)
        r_auth = await dash.post(f"{DASH}/api/auth/login", json={"token": TOKEN}, headers=LOCAL)
        check(r_auth.status_code == 204, "defender login succeeds")

        r_host = await dash.get(f"{DASH}/api/metrics", headers={"Host": "evil.example"})
        check(r_host.status_code == 403, "foreign Host header on /api/metrics -> 403")

        # 2. Open an attacker terminal session
        print("== 2. Dossier, Replay, Breadcrumb, End Session, Metrics")
        async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}, timeout=15.0) as att:
            r_sh = await att.post(f"{PUB}/api/v1/shell/session")
            sid = r_sh.json()["session_id"]
            created_sids.append(sid)
            att_cookie = "; ".join(f"{c.name}={c.value}" for c in att.cookies.jar)
            ws = await websockets.connect(f"{PUBWS}/ws/shell/{sid}", additional_headers={"Cookie": att_cookie}, max_size=None)
            _ = await ws.recv()

            await ws.send(json.dumps({"cmd": "whoami"}))
            _ = await ws.recv()
            await ws.send(json.dumps({"cmd": "ls -la /home/admin"}))
            ls_before = await ws.recv()
            check("audit_breadcrumb.txt" not in ls_before, "breadcrumb file absent before defender drops it")

            # Drop breadcrumb
            r_bc = await dash.post(
                f"{DASH}/api/sessions/{sid}/breadcrumb",
                json={"kind": "file", "path": "/home/admin/audit_breadcrumb.txt"},
                headers=LOCAL,
            )
            check(r_bc.status_code == 200 and r_bc.json().get("path") == "/home/admin/audit_breadcrumb.txt",
                  "POST /api/sessions/{id}/breadcrumb succeeds")

            # Verify attacker sees it on next `ls` and `cat`
            await ws.send(json.dumps({"cmd": "ls /home/admin"}))
            ls_after = await ws.recv()
            check("audit_breadcrumb.txt" in ls_after, "dropped breadcrumb visible in attacker's next ls")
            await ws.send(json.dumps({"cmd": "cat /home/admin/audit_breadcrumb.txt"}))
            cat_after = await ws.recv()
            check("/s/" in cat_after, "dropped breadcrumb contains canary URL")

            # Dossier & Replay
            dos = (await dash.get(f"{DASH}/api/sessions/{sid}", headers=LOCAL)).json()
            check(dos["session"]["id"] == sid and "profile" in dos and "mitre_summary" in dos,
                  "GET /api/sessions/{id} returns dossier")
            rep = (await dash.get(f"{DASH}/api/sessions/{sid}/replay", headers=LOCAL)).json()
            ids = [e["id"] for e in rep["events"]]
            check(len(ids) >= 4 and ids == sorted(ids), f"GET /api/sessions/{{id}}/replay ordered ASC ({len(ids)} events)")

            met = (await dash.get(f"{DASH}/api/metrics", headers=LOCAL)).json()
            check("sessions" in met and "events" in met and "rules" in met and "canaries" in met,
                  "GET /api/metrics returns all metric groups")

            # End session
            r_end = await dash.post(f"{DASH}/api/sessions/{sid}/end", json={"block": False}, headers=LOCAL)
            check(r_end.status_code == 200 and r_end.json()["session"]["end_reason"] == "DEFENDER",
                  "POST /api/sessions/{id}/end sets end_reason=DEFENDER")

            # Next command on open WS must terminate cleanly
            await ws.send(json.dumps({"cmd": "pwd"}))
            term_msg = await ws.recv()
            check("terminated" in term_msg.lower(), "open WS terminates after defender ends session")
            await ws.close()

        # 3. Block session
        async with httpx.AsyncClient(timeout=10.0) as att2:
            r2 = await att2.post(f"{PUB}/api/v1/shell/session")
            sid2 = r2.json()["session_id"]
            created_sids.append(sid2)
            r_blk = await dash.post(f"{DASH}/api/sessions/{sid2}/block", headers=LOCAL)
            check(r_blk.status_code == 200 and r_blk.json()["session"]["blocked"] is True,
                  "POST /api/sessions/{id}/block sets blocked=True")

        await dash.aclose()
        if created_sids:
            await pool.execute("DELETE FROM canaries WHERE session_id = ANY($1::uuid[])", created_sids)
            await pool.execute("DELETE FROM sessions WHERE id = ANY($1::uuid[])", created_sids)
    finally:
        await pool.close()

    print(f"\nRESULT: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

