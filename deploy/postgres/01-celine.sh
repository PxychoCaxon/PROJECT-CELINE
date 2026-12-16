#!/bin/sh
# Sourced by the official PG17 entrypoint on an empty data directory only.
(
    set -eu
    CELINE_APP_PASSWORD=$(cat /run/celine-db/password)
    export CELINE_APP_PASSWORD
    psql -X -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<'SQL'
\getenv app_password CELINE_APP_PASSWORD
SET password_encryption = 'scram-sha-256';
CREATE ROLE celine_world LOGIN PASSWORD :'app_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE celine_world OWNER celine_world;
REVOKE ALL ON DATABASE celine_world FROM PUBLIC;
SQL
)
