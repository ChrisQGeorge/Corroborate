#!/usr/bin/env bash
# Restores a dump made by scripts/backup-keycloak.sh. See docs/implementation-notes.md, "Keycloak database backup".
#   scripts/restore-keycloak.sh --project NAME --identity-home GNUPGHOME --in FILE [--replace]
#                               [-f COMPOSE_FILE]... [--env-file FILE]
# The dump is loaded into a scratch database that replaces `keycloak` only after the whole load succeeded, so a
# failed restore leaves the existing database as it was. Stored login sessions are not carried over.
# Exit: 0 restored, 3 the database has tables and --replace was not given, 2 usage, 1 any other failure.
set -euo pipefail
umask 077

usage() {
  echo "usage: $0 --project NAME --identity-home GNUPGHOME --in FILE [--replace] [-f COMPOSE_FILE]... [--env-file FILE]" >&2
  exit 2
}
die() { echo "restore: $*" >&2; exit 1; }

project=""; identity=""; in=""; replace=0; files=(); env_file=()
while [[ $# -gt 0 ]]; do
  if [[ $1 == --replace ]]; then replace=1; shift; continue; fi
  [[ $# -ge 2 ]] || usage
  case $1 in
    --project) project=$2 ;;
    --identity-home) identity=$2 ;;
    --in) in=$2 ;;
    -f) files+=(-f "$2") ;;
    --env-file) env_file=(--env-file "$2") ;;
    *) usage ;;
  esac
  shift 2
done
[[ -n $project && -n $identity && -n $in ]] || usage
for t in docker gpg sha256sum; do command -v "$t" >/dev/null || die "missing tool: $t"; done
[[ -f $in && -r $in ]] || die "backup file not readable: $in"
[[ -f $in.sha256 && -r $in.sha256 ]] || die "checksum file not readable: $in.sha256"
[[ -d $identity ]] || die "no such GNUPGHOME: $identity"
compose=(docker compose -p "$project" ${files[@]+"${files[@]}"} ${env_file[@]+"${env_file[@]}"})

# Both checks run before the deployment is touched.
read -r expected _ <"$in.sha256" || true
actual="$(sha256sum <"$in")"
[[ -n $expected && $expected == "${actual%% *}" ]] || die "checksum mismatch: $in"
decrypt() { gpg --homedir "$identity" --batch --quiet --decrypt "$in"; }
decrypt >/dev/null || die "cannot decrypt $in (damaged file or wrong key)"

running() { [[ -n "$("${compose[@]}" ps --status running -q "$1")" ]]; }
sql() { # database, then psql arguments
  local db=$1; shift
  "${compose[@]}" exec -T keycloak-db psql -X -q -A -t -v ON_ERROR_STOP=1 -U keycloak -d "$db" "$@" </dev/null
}

if ! running keycloak-db; then
  "${compose[@]}" up -d --wait --wait-timeout 180 keycloak-db >&2 || die "keycloak-db did not start"
fi
# TCP, not the socket: the temporary server of a first initialisation listens on the socket only.
for ((i = 0; ; i++)); do
  "${compose[@]}" exec -T keycloak-db pg_isready -q -h 127.0.0.1 -U keycloak </dev/null && break
  [[ $i -lt 120 ]] || die "keycloak-db is not accepting connections"
  sleep 1
done

exists="$(sql postgres -c "SELECT count(*) FROM pg_database WHERE datname = 'keycloak'")"
tables=0
if [[ $exists != 0 ]]; then
  tables="$(sql keycloak -c "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')")"
fi
if [[ $tables != 0 && $replace != 1 ]]; then
  echo "restore: database keycloak of project $project has $tables tables; pass --replace to overwrite it" >&2
  exit 3
fi

was_running=0; swapped=0
cleanup() {
  local status=$?
  if [[ $status -ne 0 ]]; then
    if [[ $swapped == 0 ]]; then
      sql postgres -c "DROP DATABASE IF EXISTS keycloak_restore WITH (FORCE)" >/dev/null 2>&1 || true
      [[ $was_running == 0 ]] || "${compose[@]}" start keycloak >&2 || true
    fi
    exit 1   # psql and pg_restore have their own codes; 3 keeps its one meaning
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if running keycloak; then
  was_running=1
  "${compose[@]}" stop keycloak >&2
fi

sql postgres -c "DROP DATABASE IF EXISTS keycloak_restore WITH (FORCE)"
sql postgres -c "CREATE DATABASE keycloak_restore TEMPLATE template0"
decrypt | "${compose[@]}" exec -T keycloak-db \
  pg_restore -U keycloak -d keycloak_restore --no-owner --exit-on-error --single-transaction ||
  die "load failed; the existing database is unchanged"
[[ "$(sql keycloak_restore -c "SELECT count(*) FROM realm WHERE name = 'master'")" == 1 ]] ||
  die "the dump is not a Keycloak database; the existing database is unchanged"
# Sessions ended after the dump was taken must not come back.
sql keycloak_restore --single-transaction -c "DELETE FROM offline_client_session" -c "DELETE FROM offline_user_session"

if [[ $exists != 0 ]]; then
  sql postgres -c "DROP DATABASE IF EXISTS keycloak_previous WITH (FORCE)"
  sql postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'keycloak'" >/dev/null
  # One transaction: either both renames happen or neither does.
  sql postgres --single-transaction \
    -c "ALTER DATABASE keycloak RENAME TO keycloak_previous" \
    -c "ALTER DATABASE keycloak_restore RENAME TO keycloak"
else
  sql postgres -c "ALTER DATABASE keycloak_restore RENAME TO keycloak"
fi
swapped=1
sql postgres -c "DROP DATABASE IF EXISTS keycloak_previous WITH (FORCE)"

"${compose[@]}" up -d --wait --wait-timeout 600 keycloak >&2 || die "database restored, but keycloak did not become healthy"
echo "restored $in into project $project"
