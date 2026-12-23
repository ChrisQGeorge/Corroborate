# Secret rotation

Rotate after any suspected exposure, when a person with access leaves, and otherwise yearly. Every procedure here ends
sessions or restarts services, so announce it first where there are users.

## Development: `scripts/rotate-secrets.sh`

    scripts/rotate-secrets.sh                    # uses ./.env
    ENV_FILE=<file> scripts/rotate-secrets.sh    # an isolated instance (tests/stack/README.md)

The stack must be running. It takes a few minutes, during which sign-in is unavailable. It replaces the database,
Valkey, proxy client, proxy cookie, seed client, bootstrap admin and test user secrets, updates the env file and the
mounted secret files, ends every session and prints no values. Staging and production env files are refused.
`tests/stack/test_rotate_secrets_live.py` runs it against an isolated instance.

It stops Keycloak to create a temporary administrator client, and deletes that client at the end.

**If it stops part way**, it says at which step and leaves `<env file>.before-rotation` holding the previous values.

- Before "while changing the database password": nothing has changed. `docker compose up -d keycloak`, delete the
  backup file and run again.
- At that step or later: keep the new values and finish by hand with the table below, or restore the backup over the
  env file, run `scripts/init-secrets.sh` to rewrite `secrets/dev/`, set the database password back (first row) and
  `docker compose up -d --force-recreate`.
- Delete any client in the `master` realm whose ID starts with `tmp-rotate-`.

## Staging and production: by hand

No script covers these, and the steps have not been rehearsed against a staging or production deployment. Values are
files in `secrets/<env>/` (mode 0444 inside a 0700 directory: `chmod 600`, write without a trailing newline,
`chmod 444`). Run Compose with the environment's env file and overlay.

| Secret file | Also change | Then recreate |
|---|---|---|
| `kc_db_password` | first: `ALTER ROLE keycloak PASSWORD '...'` in `psql` inside `keycloak-db`, entered on stdin | `keycloak` |
| `valkey_password` | | `valkey`, `oauth2-proxy` |
| `oauth2_proxy_client_secret` | client `corroborate-web`, realm `corroborate`, in the admin console: the realm import does not update an existing realm | `oauth2-proxy`, `keycloak` |
| `oauth2_proxy_cookie_secret` (exactly 32 bytes) | flush Valkey and sign out all sessions in the realm | `oauth2-proxy` |
| `kc_seed_client_secret` | client `corroborate-seed`, realm `master` | `keycloak` |
| `kc_admin_password` | the user's password in the `master` realm; the file alone changes nothing on an existing database | |
| `smtp_password` | issue the new one at the mail relay | `keycloak`, `alertmanager` |

    docker compose ... up -d --force-recreate <services>

Afterwards sign in once, request a password reset mail and check that an alert mail still arrives.

## Other credentials

- **Backup key** (`scripts/backup-keycloak.sh`): make a new pair and use its public key from then on. Old backups
  still need the old private key.
- **Caddy local CA** (development only): remove the `caddy_data` volume and trust the new root certificate.
- **Registry and repository credentials**: revoke and reissue at the issuer.
