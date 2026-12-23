# Implementation notes

Wiring decisions and deviations that are not obvious from the configuration.

## oauth2-proxy back-channel

oauth2-proxy runs with `skip_oidc_discovery`. The issuer and login URL are the public HTTPS URLs; token, JWKS,
userinfo and logout calls go to `http://keycloak:8080/auth/...` on the internal network. This avoids mounting a CA
into the proxy or aliasing the public hostname internally. Because of this call, the realm's `sslRequired` setting is
`external`; `all` requires moving the back-channel to TLS first.

## Networks

The compose files declare one network per link between services, so a service reaches only what it shares a network
with. Only `caddy` shares one with `api` and `web`, only `keycloak` with `keycloak-db`, and only `oauth2-proxy` with
`valkey`. `auth_net` holds `caddy`, `oauth2-proxy` and `keycloak`, which all call each other. The API checks no shared
secret on the identity headers: the boundary is this membership. It does not cover processes on the docker host, which
can reach container addresses.

`tests/config/test_compose_networks.py` pins the membership per environment, and
`tests/stack/test_network_isolation_live.py` probes a running instance. A new service or network is added to the
tables in the first file.

In staging and prod, `keycloak` also joins `egress`, its only route to the external SMTP relay. `egress` publishes no
ports and no other service joins it. It does not restrict which hosts `keycloak` may contact.

## Identity headers

The API identifies an account by the Keycloak `sub`. oauth2-proxy puts it in `X-Auth-Request-User`, and Caddy copies
that header, `X-Auth-Request-Preferred-Username` and `X-Auth-Request-Email` under their own names. The API answers 401
unless exactly one `X-Auth-Request-User` header holds a canonical lowercase UUID. Username and email are display only.
`GET /api/me` returns `id`, `user` and `email`. Data that records an owner (none exists yet) must key on `id`.

A username that is deleted and registered again receives a new `sub`, so it is a different account. The realm must keep
the client scopes that supply the claims: `basic` (`sub`) and `profile` (`preferred_username`).

No user claim override (`user_id_claim`, `oidc_user_claim`) may be set in the oauth2-proxy configuration: it would
replace the `sub` in `X-Auth-Request-User`.

## Logout

`/oauth2/sign_out?rd=/` ends both sessions. The proxy calls Keycloak's logout endpoint over the back-channel with the
stored `id_token` (`backend_logout_url`), so the SPA does not need to build a Keycloak logout URL.

## Header stripping and edge routing

- Caddy strips client-supplied proxy and identity headers on every request, then sets its own.
  `X-Requested-With` is kept because it is the CSRF header.
- `Authorization` is removed for `/api`, `/oauth2` and the SPA only. Keycloak's admin and account APIs need bearer
  tokens.
- The `/api` handler is wrapped in `route {}`; without it Caddy runs `forward_auth` before the CSRF response.
- `header_up X-Forwarded-Proto https` is set on every proxy, because it is otherwise forwarded empty after the strip.
- `strict_sni_host` requires Host to equal the TLS SNI, `auto_https disable_redirects` keeps a single HTTPS port,
  and a catch-all site answers 421 for any other Host.
- `trusted_proxy_ips` only states who may supply `X-Forwarded-For`. `trusted_ips` and skip-auth settings must never
  be added, because they bypass authentication.

## Admin console and master realm

The public listener serves Keycloak by allow-list: `/auth/realms/corroborate/`, `/auth/resources/` and
`/auth/robots.txt`, without client registration. It refuses any request target under `/auth` that contains
percent-encoding, `;`, a backslash, `//` or a dot segment, because Keycloak reads these differently from the edge's path
matcher.

The admin console, admin API and `master` realm are served by a second listener (plain HTTP, port 8081 in the edge
container), which every overlay publishes on the docker host's `127.0.0.1` only (`KC_OPS_PORT`, default 8180). The
listener accepts the host names `localhost` and `127.0.0.1` and connections from the gateway of the `edge` network, so
other containers are refused.

- Local: `http://localhost:8180/auth/admin/`.
- Remote: `ssh -L 8180:127.0.0.1:8180 <host>`, then the same URL. The local port must equal `KC_OPS_PORT`.
- Docker Engine 28 or later is required: older releases let hosts on the same network segment reach ports published on
  loopback.

`scripts/harden-master-realm.sh` sets up the `master` realm, which the realm import does not cover: temporary lockout
after 5 failures, login and admin events kept 7 days, a required second factor (security key if the account has one,
otherwise a one-time code enrolled at first login), no password grant, and a `corroborate-seed` service account limited
to user management in the application realm and read access to settings. Run it after the first start; until then the
console is not usable over the operator listener. Run it again any time, or with `--check`; drift is reported with a
recovery procedure that needs Keycloak stopped.

The console's first login enrols the second factor, so whoever logs in first chooses it: log in directly after running
the script. A session opened before the script ran stays valid until it expires.

### Retiring the bootstrap admin

1. In the console, create a personal user in `master`, assign the realm role `admin` and set a password.
2. Log in as that user and enrol the second factor.
3. Delete `kcadmin` (the value of `KC_ADMIN`).

The bootstrap variables have no effect once the `master` realm exists. The scripts keep working: they use
`corroborate-seed`.

## Rate limits, size limits and client addresses

The edge asks the `ratelimit` service (the web image's unprivileged nginx base with `limit_req`, no extra module or
build) before it proxies a public `/auth`, `/oauth2` or `/api` request. Limits are per client address
(`ratelimit/nginx.conf`):

| class | requests | rate / burst |
|---|---|---|
| login | POST login form and token endpoint | 20 per minute / 10 |
| register | POST registration form | 5 per minute / 5 |
| reset | POST credential reset and required-action forms | 10 per minute / 5 |
| oauth2 | `/oauth2/*` | 60 per minute / 20 |
| api | `/api/*` | 10 per second / 40 |
| other | the rest of `/auth/*` | 20 per second / 100 |

Over the limit the edge answers 429 with `Retry-After: 60`. If the service is down, these paths answer 502: nothing is
served unchecked. No key contains a user name or anything else the caller chooses, so one address cannot lock out
another; the per-account lock stays Keycloak's temporary lockout. The
static application is not rate limited. Behind a shared address (NAT), users share a budget.

The public site refuses request bodies over 1 MB with 413, and request headers over 64 KB. Slow headers are cut off
after 10 s, slow bodies after 30 s. The operator listener has the timeouts but no body limit.

The edge is the first hop and overwrites `X-Forwarded-For`; production
publishes on an IPv4 address. A proxy or CDN in front of the edge
changes this and needs `trusted_proxies` and the limiter's `set_real_ip_from` reviewed.

Suites that log in repeatedly can raise the limits with `tests/stack/stack.sh up --file tests/stack/relaxed-limits.yml`.

## Keycloak

- `--features-disabled` lists unused features, including ones that are on by default. An unknown name stops the server
  at boot, so a version bump starts by checking every name. `tests/stack/test_keycloak_version_live.py` pins the enabled
  set, and a new default feature fails it until reviewed.
- Self-registration asks for no password. The user verifies the email address first and then sets one. The order comes
  from the `requiredActions` priorities in the realm file, which an import takes as written.
- `--import-realm` skips a realm that already exists: a change to the realm file does not reach an existing database.
- An upgrade migrates the database one way, so rolling back means restoring a backup. `tests/stack/upgrade-keycloak.sh`
  rehearses the upgrade from the previous version on a copy of a volume. Locked-out state held in memory by 26.6 is not
  carried over; from 26.8 login failures are stored in the database.
- 26.8 requires a successful STARTTLS upgrade when `KC_SMTP_STARTTLS` is true: a relay without STARTTLS gets no mail.
- Direct access grants are off for the application client. The master realm keeps Keycloak's default `admin-cli`
  grant until `scripts/harden-master-realm.sh` turns it off.
- No identity providers are configured and `identity-brokering-api` is disabled. The `manage-account-links` role has
  not been removed per user.
- The passkey feature is on. Registration is through the `webauthn-register-passwordless` required action or the
  account console. The browser, reset-credentials and direct grant flows are copies with one added check (see "Passkey
  for moderator and admin").

## Account settings and events

The realm file sets these; `tests/config/test_keycloak_realm.py` pins them and `tests/stack/test_realm_*_live.py`
exercises them.

- Keycloak is built from `keycloak/Dockerfile`: the pinned image, the breached-password list and a small extension
  compiled against that image's own jars (`keycloak/providers/`).
- Password list: the entries of 12 or more characters from a SecLists list at a pinned commit, rebuilt by
  `scripts/gen-password-denylist.sh`. The comparison ignores case.
- User profile: `username`, `email`, an optional `pseudonym` (3 to 40 characters, not unique) and `resetNotBefore`
  (administrators only, written by the extension). Unmanaged attributes are off.
- Login events expire after 7 days. Admin events are kept without expiry, as the record of administrative changes.
- The built-in `email` listener is limited to credential changes and removals. The extension
  (`corroborate-account-events`) mails the previous address after an email change, ends the account's other sessions
  after a password change or reset, and retires reset links issued before a password change or a newer request.
- The extension uses internal Keycloak interfaces (event listener, action-token handler, mail sender, reset-mail step,
  update-email action), so a version bump must run the
  realm live tests. The extension's replacement of the `reset-credentials` handler has the same id and a higher order.
- A reset link is accepted while it was issued after `resetNotBefore` minus 20 seconds. The margin covers sending the
  mail and stays below the 30 second cooldown between two reset mails.
- The reset request takes at least 200 ms, waited out after the database commit, and its mail is sent from a
  background queue. A mail that cannot be sent is logged by Keycloak and not reported to the person asking.
- A verification link lasts 1 hour. After that, "Forgot password" recovers an account that was never activated.
- An unconfirmed email change does not hold later sign-ins on the email form; the mailed link still confirms it.
- Recovery by mail asks for an enrolled one-time code. A lost code needs the operator to remove it.
- Sensitive account actions ask for the password again when the last authentication is older than 5 minutes.
- "Sign out all devices" in the account console ends every Keycloak session. The application holds no session code:
  oauth2-proxy drops each of its sessions when the next refresh is refused, at most `cookie_refresh` (4 minutes) later.
  It is not immediate, and oauth2-proxy has no back-channel logout receiver.
- The proxy cookie lasts 90 days, the longest Remember Me session. Shorter Keycloak limits still apply, again at the
  next refresh.
- A reset link opened in a browser other than the one that requested it sets the password without signing in.
- The application realm's `admin-cli` client is disabled.

## Passkey for moderator and admin

- Realm roles `moderator` and `admin` each contain the marker role `privileged`. None is a default role, and `admin`
  grants no Keycloak console right.
- An account holding `privileged` signs in by passkey only. Its password is refused with "Sign in with a passkey.",
  with or without a one-time code, by the browser flow, the reset flow and the direct grant flow. A password sign-in
  never offers to register a passkey. Other accounts are not asked for one.
- The extension ends a privileged sign-in that used no passkey (a mailed link, or a login begun before the grant), and
  ends every session, offline sessions included, when an account gains the role by a role grant, by joining a group or
  through a role added to its group. A passkey that such an account registers without a passkey sign-in is removed.
  The api/proxy session then ends at its next refresh.
- Roles are granted to users directly.
- The check is made at sign-in, not per request. The api has no role checks yet.
- Grant: the user registers a passkey (two are recommended) in the account console, then the operator grants the role
  in the administration console.
- Lost passkey: the operator removes the role, the user registers a new passkey, the operator grants the role again.
  Password reset is not available to these accounts.
- An existing database does not receive the roles or flows from the realm file (see "Keycloak").

## Alerts

- Signals and limits: design doc 06 §4.1. Keycloak's event metrics were not used: they have no account or address label
  and do not cover admin events.
- Keycloak's `jboss-logging` listener writes the events. Successes are raised from debug to info. The syslog format is
  `[category] message` with octet framing; rules select on the MSGID (the category) and read fields from the start of
  the line. The server escapes quotes inside values, which `test_alerts_live.py` checks with a forged username.
- The realm of an admin event is the administrator's, not the realm that was changed. The target is in the resource path.
- `keycloak` does not depend on the alert services, and syslog is asynchronous: sign-in works while the log store is down.
- `alerting/start-alertmanager.sh` renders the mail configuration at start. Staging and prod require STARTTLS unless
  `KC_SMTP_SSL` is true, whatever `KC_SMTP_STARTTLS` says. The relay password stays in its secret file.
- A change to `alerting/rules.yml` or a threshold needs `docker compose up -d --force-recreate vmalert`.
- The log volume is mounted at `/home/nonroot`, the one directory of the image owned by its non-root user.

## Hardening exceptions

- Keycloak's root filesystem is not read-only: a non-optimised `start` runs the Quarkus build at boot. An optimised
  image removes the need.
- Caddy runs as root with all capabilities dropped, so its named volumes stay writable.

## Local certificate authority

In development Caddy signs certificates with its own CA. `tests/scripts/export-ca.sh` copies only the public root
certificate to the host. The root private key stays in the `caddy_data` volume, and a local CA has no name
constraints: anyone who can read that volume can issue a certificate that trusting machines accept for any domain.

- Do not mount the volume elsewhere or include it in backups that leave the host.
- Trust the CA as narrowly as possible (a dedicated browser profile or Firefox's store rather than the system store)
  and remove it when the development setup is retired.
- Compare the fingerprint printed by the script before trusting a regenerated certificate.

Staging and prod use ACME and need no exported CA.

## Image choices

The oauth2-proxy alpine variant is used only because the distroless image has no shell or `wget` for a healthcheck.
Other pin rationale is in [`design/06-operations.md`](design/06-operations.md) §9.

## Keycloak database backup

`scripts/backup-keycloak.sh` streams `pg_dump -Fc` from `keycloak-db` into `gpg` with a public key, so the host that
takes backups needs no decryption key. The private key is kept off the server.

```bash
scripts/backup-keycloak.sh  --project corroborate --recipient-file backup-pub.asc --out /srv/backups
scripts/restore-keycloak.sh --project corroborate --identity-home /path/to/gnupg --in /srv/backups/keycloak-<time>.dump.gpg
```

Staging and production add `--env-file` and both `-f` compose files. `--replace` is needed when the target database
already has tables. A dump that fails to load leaves the existing database as it was.

- The dump holds e-mail addresses, password hashes, second-factor secrets and realm signing keys.
- It does not hold `secrets/`, the env file, Caddy's data (CA and certificates) or Valkey sessions. A restored realm
  keeps the OIDC client secret and public address it was saved with, so the target needs the same
  `oauth2_proxy_client_secret` and `PUBLIC_HOSTPORT`. The same applies to the realm SMTP password.
- Stored Keycloak sessions are removed on restore; users log in again. Every other change made after the dump is lost,
  including password changes, account deletions and account blocks. These need to be re-applied after a restore.
- Restoring into a newer Keycloak migrates the schema on start. Restoring into an older one is not supported.
- Encryption does not show who produced a file, and the `.sha256` detects damage only. Backups belong in storage that
  only the operator can write to.
- Not in place: scheduling, retention and rotation of old dumps, and an off-site copy.

`tests/backup/test-backup-restore.sh` backs up one throwaway instance, restores into a second and logs in there with
the original password. Its keys have no passphrase; a passphrase-protected key is not covered.
