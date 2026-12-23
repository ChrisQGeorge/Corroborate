#!/usr/bin/env bash
# Encrypted dump of the Keycloak database. See docs/implementation-notes.md, "Keycloak database backup".
#   scripts/backup-keycloak.sh --project NAME --recipient-file PUBKEY.asc --out DIR [-f COMPOSE_FILE]... [--env-file FILE]
# pg_dump runs inside keycloak-db; only ciphertext reaches the host disk. Writes DIR/keycloak-<UTC>.dump.gpg and its
# .sha256. The host needs the public key only. Without -f, Compose reads the files of the current directory.
set -euo pipefail
umask 077

usage() {
  echo "usage: $0 --project NAME --recipient-file PUBKEY --out DIR [-f COMPOSE_FILE]... [--env-file FILE]" >&2
  exit 2
}
die() { echo "backup: $*" >&2; exit 1; }

project=""; recipient=""; out=""; files=(); env_file=()
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || usage
  case $1 in
    --project) project=$2 ;;
    --recipient-file) recipient=$2 ;;
    --out) out=$2 ;;
    -f) files+=(-f "$2") ;;
    --env-file) env_file=(--env-file "$2") ;;
    *) usage ;;
  esac
  shift 2
done
[[ -n $project && -n $recipient && -n $out ]] || usage
[[ -f $recipient && -r $recipient ]] || die "public key file not readable: $recipient"
for t in docker gpg sha256sum; do command -v "$t" >/dev/null || die "missing tool: $t"; done
compose=(docker compose -p "$project" ${files[@]+"${files[@]}"} ${env_file[@]+"${env_file[@]}"})

mkdir -p -- "$out"
name="keycloak-$(date -u +%Y%m%dT%H%M%SZ).dump.gpg"
final="$out/$name"
[[ ! -e $final && ! -e $final.sha256 ]] || die "refusing to overwrite $final"

partial=""; keyring=""; published=""
cleanup() {
  local status=$?
  [[ -z $partial ]] || rm -f -- "$partial" "$partial.sha256"
  [[ -z $keyring ]] || rm -rf -- "$keyring"
  # A dump without its checksum is not a finished backup.
  if [[ $status -ne 0 && -n $published ]]; then rm -f -- "$final" "$final.sha256"; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

partial="$(mktemp -- "$out/.$name.XXXXXX.partial")"
keyring="$(mktemp -d)"   # empty keyring: nothing on this host influences the recipient
"${compose[@]}" exec -T keycloak-db pg_dump -U keycloak -d keycloak -Fc </dev/null |
  gpg --homedir "$keyring" --no-options --batch --quiet --trust-model always \
      --recipient-file "$recipient" --encrypt >"$partial" ||
  die "dump or encryption failed; no backup written"

hash="$(sha256sum <"$partial")"
printf '%s  %s\n' "${hash%% *}" "$name" >"$partial.sha256"
published=1
mv -- "$partial" "$final"
mv -- "$partial.sha256" "$final.sha256"
published=""; partial=""
echo "$final $(stat -c %s -- "$final") bytes"
