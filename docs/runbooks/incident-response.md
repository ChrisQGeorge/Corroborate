# Incident response

Status: a short plan for the current state (login stack, no hosted service). Roles: the **operator** runs a
deployment; the **maintainer** owns the repository. One person may hold both.

## Severity

| Level | Meaning | Start within |
|---|---|---|
| 1 | Account takeover, a leaked secret or signing credential, or unauthorised administrator access | at once |
| 2 | A vulnerability that is reachable but not known to be used | 1 day |
| 3 | Everything else | next planned work |

## Sources of notice

Alert mail ([`06` §4.1](../design/06-operations.md), [implementation notes](../implementation-notes.md)):
login-failure spikes, lockouts, privileged role grants, master-realm logins and audit configuration changes. Also
private vulnerability reports ([SECURITY.md](../../SECURITY.md)) and scanner results. Nothing watches these outside
alert mail and CI, so both need to reach a mailbox that is read.

## Steps

1. **Record.** Start a private note: time noticed, source, what is known. Add each action as it is taken.
2. **Preserve.** Before restarting or rebuilding, save `docker compose logs --timestamps` to a private location and
   take a database backup ([implementation notes](../implementation-notes.md), "Keycloak database backup"). Login
   events and the alert log store keep 7 days.
3. **Contain.** Use the least that stops the harm:
   - disable the affected account in the admin console and sign out its sessions;
   - sign out every session of the realm (console: Sessions, sign out all) and rotate the proxy cookie secret;
   - stop `caddy` to take the service off the network while the rest keeps its state.
4. **Eradicate.** Fix the cause. [Rotate](secret-rotation.md) every secret the attacker could have read. Check the
   `master` realm (`scripts/harden-master-realm.sh --check`) and review users, role grants and clients for additions.
   If a container was compromised, rebuild from pinned images; if the host was, rebuild the host.
5. **Recover.** Restore from backup only if data was changed; choose a backup from before the first sign of the
   incident. Run `tests/scripts/smoke-login.sh` in development before the same change is deployed.
6. **Tell.** If account data (username, email, IP address) was exposed, tell the affected users what, when and what
   they should do. Legal notification duties depend on where the operator and users are; check them for the
   deployment. They are not decided in this repository.
7. **Review.** Within a week: cause, timeline, what detected it, what should have. Add a test for the control that
   failed. Publish an advisory once a fix is available.

## A locked account

Five failed sign-ins lock an account temporarily; the wait grows with further failures, up to the realm's
`maxFailureWaitSeconds`. The person sees the same message as for a wrong password, on purpose. Waiting or completing
"Forgot password" lifts the lock. To lift it at once, open the user in the admin console and turn off the temporary
lock. Accounts that sign in by passkey only cannot use "Forgot password"; a lost passkey is handled as described in the
[implementation notes](../implementation-notes.md#passkey-for-moderator-and-admin).

## A leaked repository or CI credential

Revoke it at the issuer first (GitHub settings, registry, mail relay), then check the audit log for its use, then
replace it. Removing it from git history does not revoke it.

## Not in place

No on-call rotation, no central log retention beyond 7 days and no tested host rebuild procedure.
