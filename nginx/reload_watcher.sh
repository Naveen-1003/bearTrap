#!/bin/sh
# nginx-reloader sidecar.
#
# The Decoy Engine never gets the Docker socket or any control over Nginx. It hands rules over through a
# shared volume and this sidecar (same image, shares the Nginx PID namespace, no network, no capabilities):
#   1. takes the candidate atomically (rename),
#   2. rejects anything that is not on a strict whitelist grammar (config-injection guard),
#   3. installs it as the live auto_vaccine.conf, validates the whole config with `nginx -t`,
#   4. on success sends SIGHUP to the Nginx master and records a known-good copy; on failure restores the
#      previous file,
#   5. writes result.json (echoing the request id) for the engine.
#
# CONTRACT for the writer (the engine, Phase 4):
#   - write the rules to /exchange/auto_vaccine.conf.tmp, then rename it to /exchange/auto_vaccine.conf.new
#     (os.replace) so the sidecar never sees a half-written file;
#   - the FIRST line must be:   # id: <1-64 chars of A-Z a-z 0-9 ->  (the engine matches result.json on it);
#   - every other non-blank line must match one of these forms (anything else is rejected):
#         # any comment
#         deny <ip or cidr>;
#         location = /<path> { return 403; }
#         if ($request_uri ~* "<signature>") { return 403; }
#         if ($args ~* "<signature>") { return 403; }
#     <signature> may contain only: A-Z a-z 0-9 % . _ space / ( ) | + = : ' -   (max 120 chars)
set -u

EXCHANGE=/exchange
CANDIDATE="$EXCHANGE/auto_vaccine.conf.new"
WORK="$EXCHANGE/.processing"
RESULT="$EXCHANGE/result.json"
LIVE=/etc/nginx/vaccine/auto_vaccine.conf
GOOD=/etc/nginx/vaccine/.good          # known-good copy (not matched by the *.conf include)
BACKUP=/tmp/auto_vaccine.conf.bak
ALIVE=/tmp/watcher.alive
DEFAULT_RULES='# managed by the BearTrap vaccinator'
MAX_BYTES=65536

IPRE='[0-9a-fA-F:./]{3,45}'
PATHRE='/[A-Za-z0-9/._-]{0,99}'
SIGRE="[A-Za-z0-9%._ /()|+=:'-]{1,120}"
GRAMMAR='^(#.*|deny '"$IPRE"';|location = '"$PATHRE"' \{ return 403; \}|if \(\$(request_uri|args) ~\* "'"$SIGRE"'"\) \{ return 403; \})$'

write_result() {
    # $1 = id, $2 = status (applied|failed), $3 = message. Only printable characters, no quotes or
    # backslashes, so the JSON is always valid.
    msg=$(printf '%s' "$3" | tr '\n\r\t' '   ' | tr -cd ' -~' | tr -d '"\\' | cut -c1-400)
    printf '{"id":"%s","status":"%s","message":"%s","ts":%s}\n' "$1" "$2" "$msg" "$(date +%s)" > "$RESULT.tmp" \
        && mv -f "$RESULT.tmp" "$RESULT"
}

restore_live() {
    if [ -s "$BACKUP" ] || [ -e "$BACKUP" ]; then cat "$BACKUP" > "$LIVE" 2>/dev/null; fi
}

apply_candidate() {
    # Take the candidate atomically so a newer one written during the apply is never lost or deleted.
    if ! mv -f "$CANDIDATE" "$WORK" 2>/dev/null; then return; fi
    rm -f "$RESULT"

    id=$(sed -n '1s/^# id: \([A-Za-z0-9-]\{1,64\}\)$/\1/p' "$WORK")
    if [ -z "$id" ]; then
        write_result unknown failed "first line must be '# id: <token>'"
        rm -f "$WORK"; return
    fi
    if [ "$(wc -c < "$WORK")" -gt "$MAX_BYTES" ]; then
        write_result "$id" failed "candidate too large"
        rm -f "$WORK"; return
    fi
    bad=$(grep -v '^[[:space:]]*$' "$WORK" | grep -vE "$GRAMMAR" | head -n 1)
    if [ -n "$bad" ]; then
        write_result "$id" failed "line not allowed by rule grammar: $bad"
        rm -f "$WORK"; return
    fi

    if [ -f "$LIVE" ]; then cp -f "$LIVE" "$BACKUP"; else : > "$BACKUP"; fi
    if ! cat "$WORK" > "$LIVE"; then
        restore_live
        write_result "$id" failed "could not write live rule file"
        rm -f "$WORK"; return
    fi

    if out=$(nginx -t 2>&1); then
        if [ "$(cat /proc/1/comm 2>/dev/null)" != "nginx" ]; then
            restore_live
            write_result "$id" failed "PID 1 is not the nginx master; refusing to signal"
        elif kill -HUP 1 2>/dev/null; then
            sleep 1
            cp -f "$LIVE" "$GOOD"
            write_result "$id" applied "config valid, nginx reloaded"
        else
            restore_live
            write_result "$id" failed "could not signal nginx master"
        fi
    else
        restore_live
        write_result "$id" failed "nginx -t rejected the rule: $out"
    fi
    rm -f "$WORK"
}

# Self-heal: if the live rule file ever makes the config invalid (e.g. the sidecar was killed mid-apply),
# restore the last known-good copy so an Nginx restart cannot crash-loop.
self_heal() {
    if nginx -t >/dev/null 2>&1; then
        [ -f "$GOOD" ] || cp -f "$LIVE" "$GOOD" 2>/dev/null
        return
    fi
    echo "live config invalid, restoring last known-good rules"
    if [ -f "$GOOD" ]; then cat "$GOOD" > "$LIVE"; else printf '%s\n' "$DEFAULT_RULES" > "$LIVE"; fi
}

echo "reload watcher started"
rm -f "$WORK"
self_heal
tick=0
while true; do
    touch "$ALIVE"
    if [ -f "$CANDIDATE" ]; then
        echo "candidate found, applying"
        apply_candidate
    fi
    tick=$((tick + 1))
    if [ "$tick" -ge 15 ]; then tick=0; self_heal; fi
    sleep 1
done
