#!/bin/sh
# One-shot bootstrap. No network, no application token.
set -eu
umask 077
fail() { printf '%s\n' "$1" >&2; exit 1; }

[ "${CELINE_DB_MODE:-}" = bundled ] ||
    fail "Bundled database requires CELINE_DB_MODE=bundled; external installations must include compose.external-db.yml."
[ -z "${DATABASE_URL:-}" ] && [ -z "${CELINE_DB_NETWORK:-}" ] ||
    fail "External database configuration detected. Use compose.external-db.yml or remove external settings before creating a new world."

pg_uid=$(id -u postgres)
pg_gid=$(id -g postgres)
app=/run/celine-db/password
admin=/run/celine-db-admin/password
# Missing credentials must never be regenerated for existing database files.
if [ ! -f "$app" ] || [ ! -f "$admin" ]; then
    contents=$(find /var/lib/postgresql/data -mindepth 1 -maxdepth 1 -print -quit)
    [ -z "$contents" ] ||
        fail "Database files exist but a credential is missing. Restore the original credential volume."
fi

ensure_secret() {
    target=$1
    owner=$2
    group=$3
    mode=$4
    if [ ! -e "$target" ]; then
        tmp=$(mktemp "${target}.tmp.XXXXXXXX")
        trap 'rm -f "$tmp"' EXIT
        od -An -v -N32 -tx1 /dev/urandom | tr -d ' \n' > "$tmp"
        [ "$(wc -c < "$tmp")" -eq 64 ] || fail "Credential generation failed."
        chmod "$mode" "$tmp"
        chown "$owner:$group" "$tmp"
        # Atomic publication, never overwriting existing credentials.
        ln "$tmp" "$target"
        rm -f "$tmp"
        trap - EXIT
    fi
    [ -f "$target" ] && [ ! -L "$target" ] &&
        [ "$(stat -c '%u:%g:%a' "$target")" = "$owner:$group:$mode" ] &&
        [ "$(wc -c < "$target")" -eq 64 ] &&
        grep -Eq '^[0-9a-f]{64}$' "$target" ||
        fail "Invalid credential file or permissions. Restore the original secret; refusing to overwrite."
}

# The gateway is UID 65532; PostgreSQL reads its login via the postgres group.
# The administrative credential is never mounted in the gateway.
ensure_secret "$app" 65532 "$pg_gid" 440
ensure_secret "$admin" "$pg_uid" "$pg_gid" 400
printf '%s\n' "Database credentials ready."
