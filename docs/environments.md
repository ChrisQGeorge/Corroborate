# Environments (dev / staging / prod)

One base file plus one overlay per environment. The base (`docker-compose.yml`) holds only shared services and is
**not startable alone**; each overlay supplies published ports, TLS/ACME, secret sources, SMTP, `APP_ENV` and the
project name (so volumes/networks never collide).

| | dev | staging | prod |
|---|---|---|---|
| start | `docker compose up -d --build` (`.env` has `COMPOSE_FILE`) | `docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml up -d --build` | same with `.env.prod` / `docker-compose.prod.yml` |
| project | `corroborate` | `corroborate-staging` | `corroborate-prod` |
| TLS | Caddy `tls internal` (`caddy/dev/`) | ACME (`caddy/acme/`), default CA Let's Encrypt **staging** | ACME, Let's Encrypt prod |
| secrets | `.env`, mirrored to `secrets/dev/` by `scripts/init-secrets.sh` | `secrets/staging/*` | `secrets/prod/*` |
| mail | Mailpit (dev overlay only) | real relay (`KC_SMTP_*`, `smtp_password`) | same |
| test user | yes (`tests/scripts/seed-test-user.sh`) | no | no |
| API `APP_ENV` | dev | staging | prod |
| extra networks | `mail_net`, `mail_ui` (Mailpit) | `egress` (Keycloak to the SMTP relay), `alert_egress` (Alertmanager to it) | same as staging |

The network layout is described in [`implementation-notes.md`](implementation-notes.md#networks). `docker compose up -d`
recreates the networks of an existing stack; volumes are unaffected.

`tests/scripts/seed-test-user.sh` and `tests/scripts/export-ca.sh` are development tools and do not check which
environment they are run against.

## First-time setup
- dev: `scripts/init-secrets.sh` (idempotent; also adds `COMPOSE_FILE`/`PUBLIC_HOSTPORT`/`HSTS_VALUE` to an older `.env`
  and writes `secrets/dev/`; **re-run it once on a checkout whose `.env` predates these settings**).
- staging/prod: `cp .env.prod.example .env.prod` (fill `PUBLIC_HOST`, `PUBLIC_HOSTPORT`, `ACME_EMAIL`, `KC_SMTP_*`, `ALERT_EMAIL_TO`),
  `scripts/init-secrets.sh --files prod`, put the relay password in `secrets/prod/smtp_password`. See `secrets/README.md`.

- every environment, after the first start: `scripts/harden-master-realm.sh` (dev) or
  `ENV_FILE=.env.prod COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml scripts/harden-master-realm.sh`, then log
  in to the console at once to enrol the second factor. See
  [`implementation-notes.md`](implementation-notes.md#admin-console-and-master-realm).
- an existing checkout: run `scripts/init-secrets.sh` (or `--files <env>`) again before `up`; it adds the
  `kc_seed_client_secret` secret.

## Realm changes and an existing database
`--import-realm` imports the realm only when it does not exist yet, so a change to `keycloak/realm-corroborate.json`
does not reach a database that already holds the realm. No migration tool exists. Either start from an empty database
volume (development: this deletes every account) or apply the changed settings by hand in the operator console, then
compare them with the realm file. After an update that changes `keycloak/`, run `docker compose up -d --build`.

## API settings (`api/app/config.py`)
`Settings` is the only code that reads the environment. `APP_ENV` = dev|staging|prod (unset = dev). In staging/prod
nothing defaults: `ALLOWED_HOSTS` missing/empty fails boot (`APP_ENV=prod: missing required setting(s) ALLOWED_HOSTS ...`),
and `localhost`, `127.0.0.1`, `*.test`, `*` entries are rejected. Any setting `NAME` may be given as `NAME_FILE=/path`
(file contents, one trailing newline stripped; `NAME_FILE` wins). `/healthz` (exactly) bypasses the Host check so the
container healthcheck works on localhost; every other route keeps the strict allow-list.

## Check that an environment renders (no stack needed)
```
# dev
docker compose -f docker-compose.yml -f docker-compose.dev.yml config >/dev/null          # needs .env + secrets/dev (init-secrets.sh)
# staging / prod with throwaway values, nothing real, nothing written outside /tmp
d=$(mktemp -d); cp -r secrets/README.md "$d" 2>/dev/null
for e in staging prod; do
  sed -e 's/^PUBLIC_HOST=$/PUBLIC_HOST=x.example.org/;s/^PUBLIC_HOSTPORT=$/PUBLIC_HOSTPORT=x.example.org/' \
      -e 's/^ACME_EMAIL=$/ACME_EMAIL=ops@example.org/;s/^KC_SMTP_HOST=$/KC_SMTP_HOST=smtp.example.org/' \
      -e 's/^KC_SMTP_FROM=$/KC_SMTP_FROM=noreply@example.org/;s/^ALERT_EMAIL_TO=$/ALERT_EMAIL_TO=ops@example.org/' .env.$e.example > "$d/env.$e"
  scripts/init-secrets.sh --files $e >/dev/null   # real random files under secrets/$e (gitignored)
  docker compose --env-file "$d/env.$e" -f docker-compose.yml -f docker-compose.$e.yml config >/dev/null && echo "$e ok"
done
```
Caddy snippets: `docker run --rm -e PUBLIC_HOST=x.example.org -e PUBLIC_PORT=443 -e PUBLIC_HOSTPORT=x.example.org -e HSTS_VALUE=max-age=1 -e ACME_EMAIL=a@b.c -e ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory -v $PWD/caddy/Caddyfile:/etc/caddy/Caddyfile:ro -v $PWD/caddy/acme:/etc/caddy/env:ro caddy:2.11.9-alpine caddy validate --config /etc/caddy/Caddyfile`
