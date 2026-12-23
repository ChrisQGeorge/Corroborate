"""Static invariants over keycloak/realm-corroborate.json (AIR-17: Keycloak realm weakening).

No off-the-shelf tool; custom assertions. A survey (docs/design/08-ai-code-risks.md) found no realm audit tool with real
adoption. keycloak-config-cli only proves the file imports; tests/scripts/static/keycloak.sh does that against a throwaway
pinned Keycloak. These tests are pure JSON (no Docker, no network) and run anywhere:

    python3 -m pytest tests/config/test_keycloak_realm.py

Realm values may be `${ENV}` substitutions. Where a security value is substituted, the test fails unless the value is on
SUBSTITUTED_OK (with a reason): a secret-bearing or security-relevant field must not silently become unknowable.

Allow-lists carry `reason` and `expires` (YYYY-MM-DD). An expired entry fails the test, so a waiver needs a fresh look.
"""
import datetime
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REALM_FILE = ROOT / "keycloak" / "realm-corroborate.json"
MIN_KEYCLOAK = (26, 8, 4)
# The exact --features-disabled list. A change needs a matching look at serverinfo (test_keycloak_version_live.py).
DISABLED_FEATURES = frozenset("""
    admin-fine-grained-authz authorization ciba cimd client-auth-federated client-secret-rotation device-flow docker dpop
    identity-brokering-api impersonation instagram-broker ipa-tuura-federation jwt-authorization-grant kerberos
    kubernetes-service-accounts oid4vc-vci oid4vc-vci-preauth-code openapi organization scim-api scripts spiffe
    step-up-authentication-saml token-exchange token-exchange-standard twitter-broker workflows
""".split())
PLACEHOLDER = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_.:\-]*\}$")

# ---- allow-lists (reason + expires, both required) ---------------------------------------------------------------------
# Security-relevant realm fields whose value is a ${ENV} substitution on purpose. Key: field, value: (reason, expires).
SUBSTITUTED_OK = {
    "sslRequired": (
        "per-environment: prod overlay sets KC_SSL_REQUIRED=all; dev keeps 'external' because the oauth2-proxy back-channel is plain HTTP "
        "on the internal docker network (see docker-compose.yml comment). tests/config checks the compose overlays separately.",
        "2027-03-21",
    ),
}
# Clients allowed to break a rule. Key: (clientId, rule), value: (reason, expires). Empty on purpose.
CLIENT_WAIVERS: dict[tuple[str, str], tuple[str, str]] = {}
# Realm-level deliberate choices: the test pins the CURRENT decision, so flipping it needs a conscious edit here with a reason.
DELIBERATE = {
    "registrationAllowed": (True, "public civic platform: anyone may sign up; verifyEmail=true is the paired control", "2027-03-21"),
    "verifyEmail": (True, "registration is open, so an unverified identity must never reach oauth2-proxy", "2027-03-21"),
    "resetPasswordAllowed": (True, "self-service reset needs SMTP; verified email is the recovery channel", "2027-03-21"),
    "editUsernameAllowed": (False, "Caddy/api treat the username as immutable identity", "2027-03-21"),
    "registrationEmailAsUsername": (False, "Caddyfile assumes the username is not the email", "2027-03-21"),
    "duplicateEmailsAllowed": (False, "one account per verified email", "2027-03-21"),
}

# ---- bounds ------------------------------------------------------------------------------------------------------------
MAX_ACCESS_TOKEN_S = 900          # 15 min
MAX_SSO_IDLE_S = 7 * 24 * 3600
MAX_SSO_MAX_S = 30 * 24 * 3600
MAX_REMEMBER_ME_S = 90 * 24 * 3600
MIN_FAILURE_FACTOR, MAX_FAILURE_FACTOR = 3, 10
MIN_WAIT_S = 30
MIN_PASSWORD_LENGTH = 12
BROWSER_FLOW_CLIENTS_WITH_PKCE = "pkce.code.challenge.method"


@pytest.fixture(scope="module")
def realm():
    return json.loads(REALM_FILE.read_text())


@pytest.fixture(scope="module")
def clients(realm):
    return realm.get("clients", [])


def _is_placeholder(v):
    return isinstance(v, str) and bool(PLACEHOLDER.match(v))


def _check_expiry(reason_expires, what):
    reason, expires = reason_expires
    assert reason.strip(), f"{what}: waiver needs a reason"
    assert datetime.date.fromisoformat(expires) >= datetime.date.today(), f"{what}: waiver EXPIRED {expires}; re-review it"


def _waived(client, rule):
    w = CLIENT_WAIVERS.get((client["clientId"], rule))
    if w:
        _check_expiry(w, f"{client['clientId']}/{rule}")
    return bool(w)


def _num(realm, key):
    v = realm.get(key)
    assert isinstance(v, int) and not isinstance(v, bool), f"{key} must be a literal integer in the export, got {v!r}"
    return v


def test_realm_file_is_valid_json_and_named():
    r = json.loads(REALM_FILE.read_text())
    assert r["realm"] == "corroborate" and r.get("enabled") is True
    assert r["realm"] != "master", "the export must never define or overwrite the master realm"


def test_ssl_required_is_external_or_all(realm):
    v = realm["sslRequired"]
    if _is_placeholder(v):
        _check_expiry(SUBSTITUTED_OK["sslRequired"], "sslRequired substitution")
        assert v == "${KC_SSL_REQUIRED}"
    else:
        assert v in ("external", "all"), f"sslRequired={v!r}: 'none' disables TLS enforcement"


@pytest.mark.parametrize("key", sorted(DELIBERATE))
def test_deliberate_realm_choices_are_pinned(realm, key):
    want, reason, expires = DELIBERATE[key]
    _check_expiry((reason, expires), key)
    assert realm[key] is want, f"{key} changed to {realm[key]!r}; pinned {want!r} because: {reason}. Change DELIBERATE with a new reason."


def test_open_registration_requires_verified_email(realm):
    assert not (realm["registrationAllowed"] and not realm["verifyEmail"]), "open registration with verifyEmail=false lets anyone mint an unverified identity"


def test_brute_force_protection_is_sane(realm):
    assert realm["bruteForceProtected"] is True
    assert MIN_FAILURE_FACTOR <= _num(realm, "failureFactor") <= MAX_FAILURE_FACTOR
    assert _num(realm, "waitIncrementSeconds") >= MIN_WAIT_S
    assert _num(realm, "maxFailureWaitSeconds") >= _num(realm, "waitIncrementSeconds")
    assert _num(realm, "minimumQuickLoginWaitSeconds") >= MIN_WAIT_S


def test_password_policy_present_and_strong(realm):
    pol = realm.get("passwordPolicy", "")
    assert pol, "passwordPolicy is missing: Keycloak then accepts any password"
    m = re.search(r"length\((\d+)\)", pol)
    assert m and int(m.group(1)) >= MIN_PASSWORD_LENGTH, f"passwordPolicy needs length({MIN_PASSWORD_LENGTH}) or more: {pol!r}"
    assert "notUsername" in pol and "notEmail" in pol


def test_token_and_session_lifetimes_bounded(realm):
    assert 0 < _num(realm, "accessTokenLifespan") <= MAX_ACCESS_TOKEN_S
    assert 0 < _num(realm, "accessTokenLifespanForImplicitFlow") <= MAX_ACCESS_TOKEN_S
    assert 0 < _num(realm, "ssoSessionIdleTimeout") <= MAX_SSO_IDLE_S
    assert 0 < _num(realm, "ssoSessionMaxLifespan") <= MAX_SSO_MAX_S
    assert _num(realm, "ssoSessionIdleTimeout") <= _num(realm, "ssoSessionMaxLifespan")
    for k in ("ssoSessionIdleTimeoutRememberMe", "ssoSessionMaxLifespanRememberMe"):
        if k in realm:  # 0 means "inherit" in Keycloak; any explicit value must stay bounded
            assert 0 <= _num(realm, k) <= MAX_REMEMBER_ME_S, f"{k} unbounded"
    if "accessCodeLifespan" in realm:
        assert 0 < _num(realm, "accessCodeLifespan") <= 300, "authorization code must be short-lived"


def test_refresh_token_reuse_disabled(realm):
    assert realm["revokeRefreshToken"] is True, "revokeRefreshToken=false allows refresh-token replay"
    assert realm.get("refreshTokenMaxReuse", 0) == 0


def test_event_logging_enabled(realm):
    assert realm["eventsEnabled"] is True, "login events are the audit trail for the auth edge"
    assert realm["adminEventsEnabled"] is True


def test_no_default_admin_or_committed_users(realm):
    assert not realm.get("users"), "users[] must be empty: no committed accounts (and so no committed credentials)"
    for u in realm.get("users", []):
        assert not u.get("credentials"), f"user {u.get('username')} carries credentials"
        assert u.get("username", "").lower() not in {"admin", "administrator", "root", "keycloak", "kcadmin"}
    assert not realm.get("credentials")
    assert realm["realm"] != "master"


def test_no_default_over_privileged_roles(realm):
    """Default roles are not exported today (Keycloak then applies its stock default-roles-corroborate = offline_access + uma_authorization).
    If the export ever defines them, they must not include admin-ish roles or offline_access."""
    dr = realm.get("defaultRole") or {}
    names = {c for c in (dr.get("composites") or {}).get("realm", [])} | {r for rs in (dr.get("composites") or {}).get("client", {}).values() for r in rs}
    bad = {n for n in names if n in {"offline_access", "realm-admin", "manage-users", "manage-realm", "manage-clients", "create-client", "impersonation"} or "admin" in n.lower()}
    assert not bad, f"default role grants {sorted(bad)}"
    assert not realm.get("defaultRoles"), "legacy defaultRoles list must stay empty"


def test_no_offline_access_by_default(realm, clients):
    for k in ("defaultDefaultClientScopes", "defaultOptionalClientScopes"):
        assert "offline_access" not in realm.get(k, []) or k == "defaultOptionalClientScopes", f"{k} grants offline_access by default"
    for c in clients:
        assert "offline_access" not in c.get("defaultClientScopes", []), f"{c['clientId']}: offline_access is a default scope (non-expiring refresh tokens)"


def test_there_is_at_least_one_client(clients):
    assert clients, "no clients: the proxy cannot log in"


def test_no_implicit_or_ropc_flows(clients):
    for c in clients:
        if c.get("implicitFlowEnabled") and not _waived(c, "implicit"):
            pytest.fail(f"{c['clientId']}: implicitFlowEnabled (tokens in URL fragment); add a CLIENT_WAIVERS entry with reason+expires or remove")
        if c.get("directAccessGrantsEnabled") and not _waived(c, "ropc"):
            pytest.fail(f"{c['clientId']}: directAccessGrantsEnabled (password grant / ROPC bypasses MFA and brute-force UX)")


def test_no_service_accounts_or_authz_services(clients):
    for c in clients:
        assert not c.get("serviceAccountsEnabled") or _waived(c, "service-account"), f"{c['clientId']}: service account enabled"
        assert not c.get("authorizationServicesEnabled") or _waived(c, "authz-services"), f"{c['clientId']}: authorization services enabled"


def test_browser_clients_use_pkce_s256(clients):
    for c in clients:
        if c.get("standardFlowEnabled") and not _waived(c, "pkce"):
            m = (c.get("attributes") or {}).get(BROWSER_FLOW_CLIENTS_WITH_PKCE)
            assert m == "S256", f"{c['clientId']}: PKCE method must be S256, got {m!r}"


def test_client_is_confidential_unless_waived(clients):
    """The browser never holds tokens or secrets (oauth2-proxy is the BFF), so public clients are not expected."""
    for c in clients:
        if c.get("publicClient") and not _waived(c, "public-client"):
            pytest.fail(f"{c['clientId']}: publicClient=true; confidential client + PKCE is the design")


def test_client_secrets_are_placeholders(clients, realm):
    for c in clients:
        if "secret" in c:
            assert _is_placeholder(c["secret"]), f"{c['clientId']}: client secret is a literal in the export; use ${{ENV}} substitution"
        assert not c.get("registrationAccessToken")
    smtp = realm.get("smtpServer") or {}
    if smtp.get("password"):
        assert _is_placeholder(smtp["password"]), "smtp password is a literal in the export"
    blob = json.dumps(realm)
    assert not re.search(r'"(?:secret|password|value|registrationAccessToken)"\s*:\s*"(?!\$\{)[^"]{6,}"', blob), "literal credential-looking value in export"


def test_redirect_uris_are_exact(clients):
    for c in clients:
        for u in c.get("redirectUris", []):
            assert u not in ("*", "+", "/*"), f"{c['clientId']}: broad redirect {u!r}"
            assert u.startswith("https://") or u.startswith("https://${"), f"{c['clientId']}: redirect {u!r} is not https"
            assert "*" not in u or _waived(c, "redirect-wildcard"), f"{c['clientId']}: wildcard in redirect URI {u!r}"
            assert not re.search(r"\$\{[^}]*\}\*|https://\*|://\*", u), f"{c['clientId']}: wildcard host {u!r}"
        if c.get("standardFlowEnabled", True):
            assert c.get("redirectUris"), f"{c['clientId']}: standard flow client without redirect URIs"
        assert c.get("rootUrl", "") in ("",) or c["rootUrl"].startswith("https://")
        post = (c.get("attributes") or {}).get("post.logout.redirect.uris", "")
        for p in filter(None, post.split("##")):
            assert p not in ("*", "+", "/*") and not p.startswith("*"), f"{c['clientId']}: broad post-logout redirect {p!r}"


def test_web_origins_are_not_broad(clients):
    for c in clients:
        for o in c.get("webOrigins", []):
            assert o not in ("*", "+", "/*"), f"{c['clientId']}: webOrigins {o!r} (CORS from any origin); the design is same-origin so this stays empty"
            assert o.startswith("https://") and "*" not in o


def test_pkce_attribute_not_weakened_to_plain(clients):
    for c in clients:
        m = (c.get("attributes") or {}).get("pkce.code.challenge.method")
        assert m != "plain"


def test_unwanted_grants_stay_off(clients):
    for c in clients:
        a = c.get("attributes") or {}
        for k in ("oauth2.device.authorization.grant.enabled", "oidc.ciba.grant.enabled", "standard.token.exchange.enabled", "client_credentials.use_refresh_token"):
            assert a.get(k, "false") == "false", f"{c['clientId']}: {k} is on"


def _keycloak_service_lines():
    """The keycloak service block of the base compose file (text scan: these tests need no YAML library)."""
    text = (ROOT / "docker-compose.yml").read_text()
    m = re.search(r"^  keycloak:\n((?:(?:    .*)?\n)+)", text, re.M)
    assert m, "no keycloak service in docker-compose.yml"
    return m.group(1)


def test_keycloak_image_pinned():
    """The compose service builds keycloak/Dockerfile, which holds the pin."""
    assert re.search(r"^    build: \./keycloak$", _keycloak_service_lines(), re.M), "keycloak is not built from ./keycloak"
    assert not re.search(r"^    image:", _keycloak_service_lines(), re.M), "an image line would bypass keycloak/Dockerfile"
    froms = re.findall(r"^FROM (\S+)", (ROOT / "keycloak" / "Dockerfile").read_text(), re.M)
    external = [f for f in froms if ":" in f]
    assert external and all(re.fullmatch(r"\S+:[\w.\-]+@sha256:[0-9a-f]{64}", f) for f in external), f"unpinned base: {external}"
    assert froms[-1] == "keycloak", "the final stage must be the pinned Keycloak image"
    m = re.fullmatch(r"quay\.io/keycloak/keycloak:(\d+)\.(\d+)\.(\d+)@sha256:[0-9a-f]{64}", external[0])
    assert m, "the first stage must be the Keycloak image as tag@sha256"
    assert tuple(map(int, m.groups())) >= MIN_KEYCLOAK, f"keycloak older than {MIN_KEYCLOAK}"


def test_disabled_features_pinned():
    found = re.findall(r"^      - --features-disabled=(\S+)", _keycloak_service_lines(), re.M)
    assert len(found) == 1, "exactly one --features-disabled option is expected"
    names = found[0].split(",")
    assert len(names) == len(set(names)), "duplicate feature name"
    assert set(names) == DISABLED_FEATURES, f"missing {sorted(DISABLED_FEATURES - set(names))}, extra {sorted(set(names) - DISABLED_FEATURES)}"
    for overlay in ("dev", "staging", "prod"):
        other = (ROOT / f"docker-compose.{overlay}.yml").read_text()
        assert "keycloak/keycloak:" not in other and "--features" not in other, f"{overlay} overlay overrides the pinned image or features"
        assert "--spi-events-listener" not in other, f"{overlay} overlay overrides the mail listener events"


def test_email_verified_before_credential_setup(realm):
    """An imported realm keeps the priorities written here, so the server's own default order does not apply."""
    order = {a["alias"]: a["priority"] for a in realm["requiredActions"]}
    for later in ("UPDATE_PASSWORD", "CONFIGURE_TOTP"):
        assert order["VERIFY_EMAIL"] < order[later], f"{later} would run before the email address is verified"


# ---- account settings (design 04) --------------------------------------------------------------------------------------
def test_password_list_policy(realm):
    assert "passwordBlacklist(common-passwords.txt)" in realm["passwordPolicy"]


def test_password_list_contents():
    words = (ROOT / "keycloak" / "password-blacklists" / "common-passwords.txt").read_text(encoding="utf-8").split("\n")
    assert words.pop() == ""
    assert len(words) >= 3000
    assert all(len(w) >= MIN_PASSWORD_LENGTH and w == w.lower() for w in words)
    assert len(words) == len(set(words))
    assert {"password1234", "123456789012"} <= set(words)
    assert "MIT License" in (ROOT / "keycloak" / "password-blacklists" / "LICENSE").read_text()
    dockerfile = (ROOT / "keycloak" / "Dockerfile").read_text()
    assert "/opt/keycloak/data/password-blacklists/common-passwords.txt" in dockerfile


def _profile(realm):
    components = realm["components"]["org.keycloak.userprofile.UserProfileProvider"]
    assert [c["providerId"] for c in components] == ["declarative-user-profile"]
    return json.loads(components[0]["config"]["kc.user.profile.config"][0])


def test_user_profile_is_minimal(realm):
    profile = _profile(realm)
    attributes = {a["name"]: a for a in profile["attributes"]}
    assert set(attributes) == {"username", "email", "pseudonym", "resetNotBefore"}
    assert "unmanagedAttributePolicy" not in profile, "unmanaged attributes must stay disabled"
    assert attributes["resetNotBefore"]["permissions"] == {"view": ["admin"], "edit": ["admin"]}
    assert attributes["pseudonym"]["validations"]["length"] == {"min": 3, "max": 40}
    assert "required" not in attributes["pseudonym"]
    assert list(realm["components"]) == ["org.keycloak.userprofile.UserProfileProvider"], (
        "other components in the export replace server defaults (keys, registration policies)")


def test_login_events_expire_after_seven_days(realm):
    assert realm["eventsExpiration"] == 7 * 24 * 3600


def test_event_listeners(realm):
    assert sorted(realm["eventsListeners"]) == ["corroborate-account-events", "email", "jboss-logging"]
    found = re.findall(r"^      - --spi-events-listener--email--include-events=(\S+)", _keycloak_service_lines(), re.M)
    assert found == ["update_credential,remove_credential"], "the mail listener must not report failed logins"


REAUTH_ACTIONS = ("CONFIGURE_TOTP", "UPDATE_PASSWORD", "UPDATE_EMAIL", "webauthn-register",
                  "webauthn-register-passwordless", "delete_credential")


@pytest.mark.parametrize("alias", REAUTH_ACTIONS)
def test_sensitive_actions_need_recent_authentication(realm, alias):
    action = next(a for a in realm["requiredActions"] if a["alias"] == alias)
    assert action["enabled"] is True
    assert 0 < int(action["config"]["max_auth_age"]) <= 300


def test_reset_link_lifetime(realm):
    assert 0 < realm["actionTokenGeneratedByUserLifespan"] <= 300


def test_remember_me_lifetimes(realm):
    assert realm["ssoSessionIdleTimeoutRememberMe"] == 30 * 24 * 3600
    assert realm["ssoSessionMaxLifespanRememberMe"] == 90 * 24 * 3600
    assert (realm["ssoSessionIdleTimeout"], realm["ssoSessionMaxLifespan"]) == (1800, 36000)


def test_admin_cli_accepts_no_grant(clients):
    client = next((c for c in clients if c["clientId"] == "admin-cli"), None)
    assert client, "without an entry the server creates a public admin-cli client with the password grant"
    assert client["enabled"] is False
    for flow in ("directAccessGrantsEnabled", "standardFlowEnabled", "implicitFlowEnabled", "serviceAccountsEnabled"):
        assert client[flow] is False, flow


# ---- passkey for moderator and admin -----------------------------------------------------------------------------------
def _flow(realm, alias):
    found = [f for f in realm["authenticationFlows"] if f["alias"] == alias]
    assert len(found) == 1, f"flow {alias!r}"
    return found[0]


def _steps(realm, alias):
    """(authenticator or sub-flow alias, requirement) in execution order."""
    ordered = sorted(_flow(realm, alias)["authenticationExecutions"], key=lambda e: e["priority"])
    return [(e.get("flowAlias") or e["authenticator"], e["requirement"]) for e in ordered]


def _config(realm, flow, authenticator):
    execution = next(e for e in _flow(realm, flow)["authenticationExecutions"] if e.get("authenticator") == authenticator)
    return next(c["config"] for c in realm["authenticatorConfig"] if c["alias"] == execution["authenticatorConfig"])


def test_privileged_roles(realm):
    roles = {r["name"]: r for r in realm["roles"]["realm"]}
    for name in ("moderator", "admin"):
        assert roles[name]["composites"] == {"realm": ["privileged"]}, f"{name} must carry only the privileged marker"
    assert not roles["privileged"].get("composite")
    default = json.dumps([realm.get("defaultRole"), realm.get("defaultRoles"), realm.get("defaultGroups"),
                          realm.get("groups")])
    assert not re.search(r'"(privileged|moderator|admin)"', default), "a privileged role is granted by default"


def test_flow_bindings(realm):
    assert realm["browserFlow"] == "browser-mfa"
    assert realm["resetCredentialsFlow"] == "reset-credentials-mfa"
    assert realm["directGrantFlow"] == "direct-grant-mfa"


@pytest.mark.parametrize("parent,subflow,prefix,passkey_exempt", [
    ("browser-mfa forms", "browser-mfa privileged needs passkey", "browser-mfa", True),
    ("reset-credentials-mfa", "reset-mfa privileged needs passkey", "reset-mfa", False),
    ("direct-grant-mfa", "grant-mfa privileged needs passkey", "grant-mfa", False),
])
def test_privileged_accounts_are_denied_without_a_passkey(realm, parent, subflow, prefix, passkey_exempt):
    assert (subflow, "CONDITIONAL") in _steps(realm, parent)
    expected = [("conditional-user-role", "REQUIRED")]
    if passkey_exempt:
        expected.append(("conditional-credential", "REQUIRED"))
    expected.append(("deny-access-authenticator", "REQUIRED"))
    assert _steps(realm, subflow) == expected
    assert _config(realm, subflow, "conditional-user-role") == {"condUserRole": "privileged", "negate": "false"}
    if passkey_exempt:
        assert _config(realm, subflow, "conditional-credential") == {"credentials": "webauthn-passwordless",
                                                                     "included": "false"}


def test_the_denial_is_reached(realm):
    """The check follows the step that identifies the account and precedes any change to it."""
    assert _steps(realm, "browser-mfa")[-1] == ("browser-mfa forms", "ALTERNATIVE")
    forms = [s for s, _ in _steps(realm, "browser-mfa forms")]
    assert forms[0] == "auth-username-password-form" and forms[-1] == "browser-mfa privileged needs passkey"
    reset = [s for s, _ in _steps(realm, "reset-credentials-mfa")]
    assert reset.index("reset-credential-email") < reset.index("reset-mfa privileged needs passkey") < reset.index(
        "reset-password")
    assert _steps(realm, "direct-grant-mfa")[-1][0] == "grant-mfa privileged needs passkey"


def test_recovery_by_mail_never_replaces_the_one_time_code():
    realm = json.loads(REALM_FILE.read_text())
    flows = {f["alias"]: f for f in realm["authenticationFlows"]}

    def steps(alias):
        for e in flows[alias]["authenticationExecutions"]:
            if e.get("flowAlias"):
                yield from steps(e["flowAlias"])
            else:
                yield e["authenticator"]

    used = list(steps(realm["resetCredentialsFlow"]))
    assert "reset-otp" not in used and "auth-otp-form" in used


def test_verification_links_outlast_reset_links():
    realm = json.loads(REALM_FILE.read_text())
    verify = int(realm["attributes"]["actionTokenGeneratedByUserLifespan.verify-email"])
    assert realm["actionTokenGeneratedByUserLifespan"] < verify <= 3600


def test_keycloak_is_healthy_only_when_the_realm_answers():
    text = (ROOT / "docker-compose.yml").read_text()
    block = text[text.index("\n  keycloak:\n"):text.index("\n  valkey:\n")]
    check = block[block.index("healthcheck:"):]
    assert "/auth/health/ready" in check and "/auth/realms/corroborate" in check
