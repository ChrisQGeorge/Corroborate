# secrets/

Real secret files for **staging** and **prod** live in `secrets/staging/` and `secrets/prod/`. Everything here
except this README and `secrets.example` is gitignored. Dev does not use this directory (it uses `.env`).

```
scripts/init-secrets.sh --files prod      # writes secrets/prod/* (random values; never overwrites existing files)
scripts/init-secrets.sh --files staging
```

Then fill in `secrets/<env>/smtp_password` by hand (or leave it empty if the relay needs no auth).
File names and meanings: `secrets.example`.

How they reach containers: compose `secrets:` bind-mounts each file at `/run/secrets/<name>`; the services read
them (postgres via `POSTGRES_PASSWORD_FILE`; Keycloak, oauth2-proxy and Valkey via a small shell wrapper that
reads the file inside the container). No secret appears in `docker compose config`, `docker inspect` env, or a
`.env` file for staging/prod.

Permissions: the containers run as different non-root uids (70, 999, 1000, 65532) and compose bind mounts keep the
host file mode, so the script writes files `0444` inside a `0700` directory owned by the operator. The directory
mode is what protects them on the host. Keep `secrets/` out of backups that leave the box unencrypted; the real
long-term home for prod values is a secret store (SOPS/age per docs/design/06 §2): decrypt into these files at
deploy time.

Rotation: replace the file, then `up -d` the services that use it (cookie secret rotation logs everyone out;
see docs/design/06 §7).
