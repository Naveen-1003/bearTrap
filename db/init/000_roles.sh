#!/bin/sh
# Runs once, on first initialisation of the Postgres data volume (before 001/002 SQL files).
# Creates the least-privilege role the Decoy Engine connects with. The superuser
# (POSTGRES_USER) is only used for initialisation, never by the application.
set -eu

: "${APP_DB_PASSWORD:?APP_DB_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v app_pw="$APP_DB_PASSWORD" <<'EOSQL'
CREATE ROLE beartrap_app LOGIN PASSWORD :'app_pw'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
EOSQL
