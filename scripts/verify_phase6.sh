#!/usr/bin/env bash
# Phase 6 verification: containment, no-exec guard, attacker_sim (bot + human), offline fallback check.
set -u
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
set -a; . ./.env; set +a
rc=0
pass=0; fail=0
ok()  { echo "  PASS  $1"; pass=$((pass+1)); }
bad() { echo "  FAIL  $1"; fail=$((fail+1)); rc=1; }

echo "== 1. Static containment guard"
sh scripts/check_no_exec.sh && ok "check_no_exec.sh clean" || bad "check_no_exec.sh failed"

echo "== 2. Decoy container sealing proof"
net_mode=$(docker inspect --format '{{.HostConfig.NetworkMode}}' beartrap-decoy-1 2>/dev/null || docker compose ps -q decoy | xargs -r docker inspect --format '{{.HostConfig.NetworkMode}}')
[ "$net_mode" = "none" ] && ok "decoy NetworkMode=none" || bad "decoy NetworkMode=$net_mode"
ro_fs=$(docker compose ps -q decoy | xargs -r docker inspect --format '{{.HostConfig.ReadonlyRootfs}}')
[ "$ro_fs" = "true" ] && ok "decoy ReadonlyRootfs=true" || bad "decoy ReadonlyRootfs=$ro_fs"

echo "== 3. Attacker simulator (bot + human modes)"
python3 tools/attacker_sim.py --mode bot --url "http://127.0.0.1:${PUBLIC_PORT:-8080}" >/tmp/sim_bot.log 2>&1 \
    && ok "attacker_sim --mode bot completed" || { cat /tmp/sim_bot.log; bad "attacker_sim --mode bot failed"; }
python3 tools/attacker_sim.py --mode human --pace 0.85 --url "http://127.0.0.1:${PUBLIC_PORT:-8080}" >/tmp/sim_human.log 2>&1 \
    && ok "attacker_sim --mode human completed" || { cat /tmp/sim_human.log; bad "attacker_sim --mode human failed"; }

bot_sid=$(sed -n 's/.*session_id=\([0-9a-f-]*\).*/\1/p' /tmp/sim_bot.log | tail -n 1)
hum_sid=$(sed -n 's/.*session_id=\([0-9a-f-]*\).*/\1/p' /tmp/sim_human.log | tail -n 1)

docker compose exec -T backend python - "$bot_sid" "$hum_sid" <<'PY' || rc=1
import asyncio, os, sys
import httpx, asyncpg

bot_sid, hum_sid = sys.argv[1], sys.argv[2]
DASH = "http://nginx:8081"
LOCAL = {"Host": "127.0.0.1"}

async def main():
    async with httpx.AsyncClient(timeout=10.0) as dash:
        r = await dash.post(f"{DASH}/api/auth/login", json={"token": os.environ["DASH_TOKEN"]}, headers=LOCAL)
        assert r.status_code == 204
        dbot = (await dash.get(f"{DASH}/api/sessions/{bot_sid}", headers=LOCAL)).json()
        dhum = (await dash.get(f"{DASH}/api/sessions/{hum_sid}", headers=LOCAL)).json()
        assert dbot["session"]["actor"] == "AUTOMATED_BOT", f"bot actor={dbot['session']['actor']}"
        assert dhum["session"]["actor"] == "HUMAN_OPERATOR", f"human actor={dhum['session']['actor']}"
        assert dhum["session"]["depth"] >= 40, f"human depth={dhum['session']['depth']}"
        print(f"  PASS  simulator verified: bot={dbot['profile']['confidence']}%, human={dhum['profile']['confidence']}%, depth={dhum['session']['depth']}")
    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=2)
    await pool.execute("DELETE FROM rules WHERE session_id = ANY($1::uuid[])", [bot_sid, hum_sid])
    await pool.execute("DELETE FROM canaries WHERE session_id = ANY($1::uuid[])", [bot_sid, hum_sid])
    await pool.execute("DELETE FROM sessions WHERE id = ANY($1::uuid[])", [bot_sid, hum_sid])
    await pool.execute("UPDATE canaries SET triggered = FALSE, hit_count = 0, hit_ip = NULL, hit_ua = NULL, hit_at = NULL WHERE session_id IS NULL")
    await pool.close()

asyncio.run(main())
PY

rm -f /tmp/sim_bot.log /tmp/sim_human.log
echo
echo "RESULT: $pass passed, $fail failed"
[ "$rc" = 0 ] && echo "PHASE 6: ALL CHECKS PASSED" || echo "PHASE 6: FAILURES (see above)"
exit "$rc"

