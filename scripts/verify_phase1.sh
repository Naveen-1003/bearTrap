#!/usr/bin/env bash
# Phase 1 "done when" checks (docs/FINAL_PLAN.md section 12). Run from WSL/Linux:
#   bash scripts/verify_phase1.sh
# Requires the stack to be up: docker compose up -d --build
set -u
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
set -a; . ./.env; set +a

PUBLIC="http://127.0.0.1:${PUBLIC_PORT:-8080}"
DASH="http://127.0.0.1:${DASHBOARD_PORT:-8081}"
pass=0; fail=0
# The defender API requires the dashboard token: sign in once and reuse the cookie.
JAR=$(mktemp)
trap 'rm -f "$JAR"' EXIT
curl -s -c "$JAR" -o /dev/null -X POST -H 'content-type: application/json' \
    -d "{\"token\":\"$DASH_TOKEN\"}" "$DASH/api/auth/login"

ok()   { echo "  PASS  $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL  $1"; fail=$((fail+1)); }
check() { # check "description" command...   (passes when the command exits 0)
    local d="$1"; shift
    if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi
}
dc() { docker compose exec -T "$@"; }

echo "== 0. Waiting for services to become healthy (max 90s)"
for _ in $(seq 1 45); do
    notready=0
    for s in postgres decoy backend nginx nginx-reloader; do
        [ "$(docker inspect --format '{{.State.Health.Status}}' "beartrap-${s}-1" 2>/dev/null)" = healthy ] || notready=1
    done
    [ "$notready" = 0 ] && break
    sleep 2
done

echo "== 1. Services"
for s in postgres decoy backend nginx nginx-reloader; do
    st=$(docker inspect --format '{{.State.Health.Status}}' "beartrap-${s}-1" 2>/dev/null || echo missing)
    [ "$st" = healthy ] && ok "$s healthy" || bad "$s is '$st'"
done
ec=$(docker inspect --format '{{.State.ExitCode}}' beartrap-init-perms-1 2>/dev/null || echo x)
[ "$ec" = 0 ] && ok "init-perms exited 0" || bad "init-perms exit code '$ec'"

echo "== 2. Engine health (defender port)"
code=$(curl -s -b "$JAR" -o /tmp/health.json -w '%{http_code}' "$DASH/api/health")
[ "$code" = 200 ] && ok "/api/health 200 (db+decoy+ghost+volumes)" || { bad "/api/health returned $code"; cat /tmp/health.json; }

echo "== 3. Database"
tables=$(dc postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from pg_tables where schemaname='"'"'public'"'"'"' | tr -d '\r')
[ "$tables" = 6 ] && ok "6 tables present" || bad "expected 6 tables, got '$tables'"
role=$(dc postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select rolsuper::text||rolcreatedb::text||rolcreaterole::text from pg_roles where rolname='"'"'beartrap_app'"'"'"' | tr -d '\r')
[ "$role" = falsefalsefalse ] && ok "app role is not superuser/createdb/createrole" || bad "app role flags: '$role'"
appsql() { dc -e PGPASSWORD="$APP_DB_PASSWORD" postgres psql -h 127.0.0.1 -U beartrap_app -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -Atc "$1"; }
check "app role can INSERT/SELECT/DELETE a session" \
    appsql "insert into sessions(ip,surface) values ('203.0.113.7','TERMINAL'); delete from sessions where ip='203.0.113.7';"
if appsql "create table hax(x int)" >/dev/null 2>&1; then bad "app role can CREATE TABLE (should be denied)"; else ok "app role cannot CREATE TABLE"; fi
if appsql "insert into sessions(ip,surface) values ('203.0.113.8','BOGUS')" >/dev/null 2>&1; then
    bad "CHECK constraint did not reject bad surface"; else ok "CHECK constraint rejects bad surface"; fi

echo "== 3b. M2 schema (attacker-keyed world, milestones, per-bait canaries)"
SID=00000000-0000-0000-0000-0000000000a1
check "world + session + milestone + credential canary insert" appsql "
  insert into world_state(attacker_key) values ('vtest');
  insert into sessions(id,attacker_key,ip,surface) values ('$SID','vtest','203.0.113.20','TERMINAL');
  insert into milestones(session_id,kind,detail,points) values ('$SID','CRED_FOUND','/opt/backups/.env.bak',8);
  insert into canaries(session_id,kind,placement,filename,secret) values ('$SID','CREDENTIAL','.env.bak','svc credential','canary-secret-1');"
expect_fail() { # expect_fail "description" "sql"
    if appsql "$2" >/dev/null 2>&1; then bad "$1 (was accepted)"; else ok "$1"; fi
}
expect_fail "same milestone cannot be counted twice" "insert into milestones(session_id,kind,detail,points) values ('$SID','CRED_FOUND','/opt/backups/.env.bak',8)"
expect_fail "credential canary secrets are unique" "insert into canaries(kind,filename,secret) values ('CREDENTIAL','dup','canary-secret-1')"
expect_fail "canary kind is restricted" "insert into canaries(kind,filename) values ('EMAIL','x')"
expect_fail "end_reason is restricted" "update sessions set end_reason='BORED' where id='$SID'"
expect_fail "session cannot point at a non-existent world" "insert into sessions(attacker_key,ip,surface) values ('nope','203.0.113.21','TERMINAL')"
expect_fail "milestone points cannot be negative" "insert into milestones(session_id,kind,detail,points) values ('$SID','PERSISTENCE','x',-1)"
check "events accept tarpit columns (command_class, delay_ms)" appsql "insert into events(session_id,type,input,command_class,latency_ms,delay_ms) values ('$SID','SHELL_CMD','find /','HEAVY',2400,2100)"
expect_fail "command_class is restricted" "insert into events(session_id,type,input,command_class) values ('$SID','SHELL_CMD','x','SLOW')"
appsql "delete from world_state where attacker_key='vtest'" >/dev/null 2>&1
[ "$(appsql "select attacker_key is null from sessions where id='$SID'" | tr -d '')" = t ] && ok "deleting a world detaches (not deletes) its sessions" || bad "world delete behaviour"
appsql "delete from canaries where secret='canary-secret-1'; delete from sessions where id='$SID'" >/dev/null 2>&1
[ "$(appsql "select count(*) from milestones where session_id='$SID'" | tr -d '')" = 0 ] && ok "milestones cascade with their session; test data cleaned up" || bad "cleanup"

echo "== 4. Containment (FINAL_PLAN section 5)"
[ "$(docker network inspect beartrap_backend_net --format '{{.Internal}}')" = true ] && ok "database network is internal" || bad "backend network not internal"
[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' beartrap-decoy-1)" = none ] && ok "decoy has NO network (network_mode none)" || bad "decoy network mode"
if dc decoy python -c "import urllib.request; urllib.request.urlopen('http://1.1.1.1', timeout=4)" >/dev/null 2>&1; then
    bad "decoy CAN reach the internet"; else ok "decoy cannot reach the internet"; fi
if dc decoy python -c "import socket; socket.getaddrinfo('backend', 8000)" >/dev/null 2>&1; then
    bad "decoy can resolve the engine"; else ok "decoy cannot reach the engine or the database"; fi
if dc backend python -c "import socket; socket.getaddrinfo('decoy', 8000)" >/dev/null 2>&1; then
    bad "engine can resolve the decoy over the network (should use the volume only)"; else ok "engine talks to the decoy only through the read-only volume"; fi
if dc decoy sh -c 'touch /app/x' >/dev/null 2>&1; then bad "decoy root filesystem is writable"; else ok "decoy root filesystem is read-only"; fi
[ "$(dc decoy id -u | tr -d '')" = 10002 ] && ok "decoy runs as uid 10002 (non-root)" || bad "decoy uid"
capeff=$(dc decoy sh -c "grep CapEff /proc/self/status" | awk '{print $2}' | tr -d '')
[ "$capeff" = 0000000000000000 ] && ok "decoy has zero capabilities" || bad "decoy CapEff=$capeff"
nnp=$(dc decoy sh -c "grep NoNewPrivs /proc/self/status" | awk '{print $2}' | tr -d '')
[ "$nnp" = 1 ] && ok "decoy has no-new-privileges" || bad "decoy NoNewPrivs=$nnp"
if dc backend python -c "open('/ghost/x','w')" >/dev/null 2>&1; then bad "backend can WRITE the ghost volume"; else ok "backend cannot write the ghost volume (read-only)"; fi
[ "$(dc backend id -u | tr -d '')" = 10001 ] && ok "backend runs as uid 10001 (non-root)" || bad "backend uid"
check "no process-spawning / eval in engine or decoy code" sh scripts/check_no_exec.sh

echo "== 5. Nginx gateway"
check "attacker port serves the placeholder portal (200)" sh -c "[ \$(curl -s -o /dev/null -w '%{http_code}' $PUBLIC/) = 200 ]"
check "attacker port does NOT expose /api/health" sh -c "[ \$(curl -s -o /dev/null -w '%{http_code}' $PUBLIC/api/health) = 404 ]"
check "attacker port does NOT expose /docs or /openapi.json as API docs" sh -c "! curl -s $PUBLIC/openapi.json | grep -q openapi"
check "defender port reaches the engine (with the token)" sh -c "curl -s -b $JAR $DASH/api/health | grep -q '\"status\"'"
binding=$(docker port beartrap-nginx-1 8081/tcp | head -1)
case "$binding" in 127.0.0.1:*) ok "defender port published on 127.0.0.1 only ($binding)";; *) bad "defender port binding: '$binding'";; esac
check "server_tokens off (no nginx version leak)" sh -c "! curl -sI $PUBLIC/ | grep -i '^server:.*[0-9]\\.[0-9]'"

echo "== 6. Vaccination reload path (sidecar)"
# Writes a candidate exactly as the engine must: tmp file, then atomic rename. $1 = id, rules on stdin.
write_candidate() {
    dc backend python -c "
import os, sys
body = '# id: ' + sys.argv[1] + chr(10) + sys.stdin.read()
open('/exchange/auto_vaccine.conf.tmp', 'w').write(body)
os.replace('/exchange/auto_vaccine.conf.tmp', '/exchange/auto_vaccine.conf.new')
" "$1"
}
# Waits for result.json carrying this id and prints it (empty if it never appears).
wait_result() {
    for _ in $(seq 1 20); do
        r=$(dc backend python -c "print(open('/exchange/result.json').read().strip())" 2>/dev/null || true)
        case "$r" in *"\"id\":\"$1\""*) echo "$r"; return;; esac
        sleep 1
    done
}
try_rules() { # $1 = id, rules on stdin; prints the result JSON for that id
    write_candidate "$1"
    wait_result "$1"
}

before=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/vaccine-test")
r=$(printf 'location = /vaccine-test { return 403; }
' | try_rules t1)
echo "$r" | grep -q '"status":"applied"' && ok "valid rule applied ($r)" || bad "valid rule result: '$r'"
after=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/vaccine-test")
[ "$before" = 200 ] && [ "$after" = 403 ] && ok "rule is live in Nginx (before=$before, after=$after)" || bad "rule not live (before=$before, after=$after)"

r=$(printf '%s
' 'if ($request_uri ~* "union%20select") { return 403; }' 'deny 203.0.113.99;' | try_rules t2)
echo "$r" | grep -q '"status":"applied"' && ok "signature + deny rule forms accepted" || bad "signature/deny rule result: '$r'"
sig=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/?q=union%20select%201")
[ "$sig" = 403 ] && ok "signature rule blocks the attack pattern at the gateway (403)" || bad "signature rule not enforced ($sig)"

r=$(printf 'this is not valid nginx;
' | try_rules t3)
echo "$r" | grep -q '"status":"failed"' && ok "garbage rejected" || bad "garbage result: '$r'"

# Config-injection attempts must be rejected by the grammar, before nginx even sees them.
for payload in     '} server { listen 9999; location / { return 200 pwned; } } server {'     'location / { proxy_pass http://127.0.0.1:1; }'     'root /;'     'include /etc/passwd;'     'deny 1.2.3.4; location = /x { return 200 "a"; }'; do
    r=$(printf '%s
' "$payload" | try_rules inj)
    echo "$r" | grep -q 'grammar' && ok "injection rejected by grammar: ${payload%% *}..." || bad "injection NOT rejected: '$payload' -> '$r'"
done
r=$(dc backend python -c "
import os
open('/exchange/auto_vaccine.conf.tmp','w').write('location = /x { return 403; }' + chr(10))
os.replace('/exchange/auto_vaccine.conf.tmp','/exchange/auto_vaccine.conf.new')")
sleep 3
r=$(dc backend python -c "print(open('/exchange/result.json').read().strip())")
echo "$r" | grep -q 'first line must be' && ok "candidate without '# id:' header rejected" || bad "missing-id result: '$r'"

still=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/?q=union%20select%201")
plain=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/")
[ "$still" = 403 ] && [ "$plain" = 200 ] && ok "last good rules kept after every rejected candidate, nginx still serving" || bad "state after rejections: attack=$still normal=$plain"

r=$(printf '# no rules
' | try_rules t4)
restored=$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/?q=union%20select%201")
echo "$r" | grep -q '"status":"applied"' && [ "$restored" = 200 ] && ok "rollback to an empty rule set works" || bad "rollback failed ('$r', http=$restored)"

echo "== 7. Sidecar self-heal (live rule file corrupted behind its back)"
docker exec beartrap-nginx-reloader-1 sh -c 'echo "corrupted garbage;" > /etc/nginx/vaccine/auto_vaccine.conf'
healed=no
for _ in $(seq 1 25); do
    if docker exec beartrap-nginx-1 grep -q "corrupted" /etc/nginx/vaccine/auto_vaccine.conf 2>/dev/null; then sleep 1; else healed=yes; break; fi
done
[ "$healed" = yes ] && ok "corrupted live rule file restored from the known-good copy" || bad "live rule file still corrupted after 25s"
check "nginx config valid again after self-heal" docker exec beartrap-nginx-reloader-1 nginx -t

echo
echo "client address seen by nginx for this machine's requests (informational):"
docker logs --tail 3 beartrap-nginx-1 2>&1 | tail -1
echo
echo "RESULT: $pass passed, $fail failed"
[ "$fail" = 0 ]
