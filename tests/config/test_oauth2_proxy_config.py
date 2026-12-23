"""Guards on oauth2-proxy/oauth2-proxy.cfg (TOML) plus the OAUTH2_PROXY_* env in docker-compose.yml.

No off-the-shelf tool: custom test. oauth2-proxy has no standalone lint or dry-run command (docs/design/08-ai-code-risks.md);
tests/scripts/static/oauth2-proxy.sh covers what the binary itself can check (unknown keys, bad URLs, bad cookie secret, starts and
answers /ping, anonymous /oauth2/auth is 401) and this file asserts the SECURITY posture, because "starts fine" says nothing about
whether someone added `skip_auth_regex` or flipped `cookie_secure` (AIR-03, AIR-16).
Pure plain python (3.11+ for tomllib) + PyYAML; no docker needed to run it.
"""
import ipaddress
import json
import os
import re
import tomllib
from pathlib import Path
from urllib.parse import urlparse

import pytest
import yaml

from conftest import ROOT, gap

CFG_PATH = Path(os.environ.get("OAUTH2_PROXY_CFG", ROOT / "oauth2-proxy" / "oauth2-proxy.cfg"))

# Options that bypass or weaken authentication; must be ABSENT (or the stated safe value).
FORBIDDEN_KEYS = ["skip_auth_regex", "skip_auth_routes", "skip_auth_preflight", "skip_auth_strip_headers", "api_routes",
                  "trusted_ips", "cookie_domains", "force_json_errors_off"]
SECRET_KEYS = ["client_secret", "client_secret_file", "cookie_secret", "cookie_secret_file", "redis_password", "redis_sentinel_password"]
DUR = re.compile(r"^(\d+)([smhd])$")


def seconds(v):
    m = DUR.match(str(v))
    assert m, f"unparseable duration {v!r}"
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


@pytest.fixture(scope="module")
def cfg():
    assert CFG_PATH.is_file(), f"{CFG_PATH} missing"
    return tomllib.loads(CFG_PATH.read_text())


@pytest.fixture(scope="module")
def cfg_text():
    return CFG_PATH.read_text()


@pytest.fixture(scope="module")
def compose_env():
    d = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    env = d["services"]["oauth2-proxy"].get("environment", {})
    return env if isinstance(env, dict) else dict(x.split("=", 1) for x in env)


def test_air_16_forbidden_bypass_keys_absent(cfg):
    present = [k for k in FORBIDDEN_KEYS if cfg.get(k) not in (None, [], "", False)]
    assert not present, f"auth-bypass/weakening options set: {present}"


def test_air_16_skip_auth_lists_empty_even_via_env(compose_env):
    bad = [k for k in compose_env if re.match(r"OAUTH2_PROXY_(SKIP_AUTH|API_ROUTES|TRUSTED_IPS|ALLOWED_|EMAIL_DOMAINS|COOKIE_DOMAINS|SSL_INSECURE|INSECURE_)", k)]
    assert not bad, f"compose env sets bypass/weakening options: {bad}"


def test_air_16_cookie_flags(cfg):
    assert cfg.get("cookie_secure") is True
    assert cfg.get("cookie_httponly") is True
    assert str(cfg.get("cookie_samesite")).lower() in ("lax", "strict")
    assert str(cfg.get("cookie_name", "")).startswith("__Host-"), "cookie must carry the __Host- prefix"
    assert cfg.get("cookie_path", "/") == "/"
    assert "cookie_domains" not in cfg  # __Host- forbids a Domain attribute


def test_air_16_cookie_lifetime_bounded(cfg):
    expire, refresh = seconds(cfg["cookie_expire"]), seconds(cfg["cookie_refresh"])
    assert 0 < expire <= 90 * 86400, f"cookie_expire {cfg['cookie_expire']} unbounded or > 90d"
    realm = json.loads((Path(__file__).resolve().parents[2] / "keycloak" / "realm-corroborate.json").read_text())
    assert expire == realm["ssoSessionMaxLifespanRememberMe"], "the proxy cookie must not cut a remembered session short"
    assert 0 < refresh < expire, "cookie_refresh must be set and shorter than cookie_expire"


def test_air_16_session_state_server_side(cfg):
    assert cfg.get("session_store_type") == "redis", "cookie sessions cannot be revoked server-side"


def test_air_13_no_literal_secrets_in_cfg(cfg, cfg_text):
    literal = [k for k in SECRET_KEYS if k in cfg]
    assert not literal, f"secrets must come from env/secret files, not the cfg: {literal}"
    assert not re.search(r"redis://[^@\s\"]*:[^@\s\"]+@", cfg_text), "password embedded in redis_connection_url"


def test_air_16_secrets_are_wired_from_run_secrets():
    c = (ROOT / "docker-compose.yml").read_text()
    for name in ("CLIENT_SECRET", "COOKIE_SECRET", "REDIS_PASSWORD"):
        assert re.search(rf'export OAUTH2_PROXY_{name}="\$\$\(cat /run/secrets/\w+\)"', c), f"OAUTH2_PROXY_{name} not read from /run/secrets"


def test_air_16_tokens_do_not_leave_the_proxy(cfg):
    for k in ("pass_access_token", "pass_authorization_header", "set_authorization_header", "pass_user_headers"):
        assert cfg.get(k) is False, f"{k} must be explicitly false (tokens/identity must not be forwarded to the upstream)"
    assert cfg.get("set_xauthrequest") is True, "Caddy forward_auth copies X-Auth-Request-*; set_xauthrequest must be true"


def test_air_03_no_tls_or_issuer_verification_skipped(cfg):
    assert cfg.get("ssl_insecure_skip_verify") in (None, False)
    assert cfg.get("insecure_oidc_skip_issuer_verification") in (None, False)
    assert cfg.get("insecure_oidc_skip_nonce") in (None, False)
    assert cfg.get("insecure_oidc_allow_unverified_email") is False, "must be explicit false"


def test_air_16_pkce_s256(cfg):
    assert cfg.get("code_challenge_method") == "S256"


def test_air_16_oidc_urls(cfg, compose_env):
    issuer = compose_env.get("OAUTH2_PROXY_OIDC_ISSUER_URL", cfg.get("oidc_issuer_url", ""))
    assert issuer.startswith("https://"), f"oidc issuer must be https (public URL): {issuer}"
    for k in ("OAUTH2_PROXY_LOGIN_URL", "OAUTH2_PROXY_REDIRECT_URL"):
        assert compose_env.get(k, "").startswith("https://"), f"{k} must be https"
    # back-channel is plain http on the internal network ON PURPOSE; it may only ever point at the keycloak service
    for k in ("redeem_url", "oidc_jwks_url", "profile_url", "backend_logout_url"):
        u = urlparse(cfg[k])
        assert u.scheme in ("http", "https")
        if u.scheme == "http":
            assert u.hostname == "keycloak", f"{k}: cleartext back-channel to {u.hostname}, only the internal keycloak service is allowed"


def test_air_16_whitelist_domains_exact(compose_env):
    w = compose_env.get("OAUTH2_PROXY_WHITELIST_DOMAINS", "")
    assert w, "OAUTH2_PROXY_WHITELIST_DOMAINS missing: open redirect via rd="
    assert "," not in w and "*" not in w and not w.startswith("."), f"whitelist_domains too wide: {w!r}"
    assert w == "${PUBLIC_HOSTPORT}" or re.fullmatch(r"[a-z0-9.-]+(:\d+)?", w)


def test_air_12_reverse_proxy_only_with_private_trusted_proxy_ips(cfg):
    if cfg.get("reverse_proxy"):
        ips = cfg.get("trusted_proxy_ips")
        assert ips, "reverse_proxy=true without trusted_proxy_ips trusts every sender's X-Forwarded-For"
        for n in ips:
            net = ipaddress.ip_network(n, strict=False)
            assert net.is_private and net.prefixlen >= 8, f"trusted_proxy_ips {n} not a private range"
        assert "trusted_ips" not in cfg  # that one BYPASSES auth


def test_air_16_upstream_is_auth_only(cfg):
    assert cfg.get("upstreams") == ["static://202"], "oauth2-proxy must stay an auth-only server (no proxied upstream)"


@gap("Planned hardening: document the sign-up access policy for email_domains with a `# ACCESS-POLICY:` comment "
     "(or a domain list)", "2027-01-31")
def test_air_17_email_domains_wildcard_needs_documented_policy(cfg, cfg_text):
    if cfg.get("email_domains") in (["*"], "*"):
        assert re.search(r"^\s*#\s*ACCESS-POLICY:", cfg_text, re.M), "wildcard email_domains without a documented access policy"


def test_air_16_log_options_do_not_capture_credentials(cfg):
    for k in ("request_logging", "auth_logging"):  # these log request lines incl. query strings (tokens/codes)
        assert cfg.get(k) in (None, False), f"{k} enabled"
    assert cfg.get("silence_ping_logging") is True


# The api takes X-Auth-Request-User as the account id. oauth2-proxy fills it from the `sub` claim unless overridden.
USER_CLAIM_KEYS = ("user_id_claim", "oidc_user_claim", "user_claim")


def test_account_id_claim_is_not_overridden(cfg, compose_env):
    present = [k for k in USER_CLAIM_KEYS if k in cfg]
    assert not present, f"the user claim must stay `sub`: {present}"
    env = [k for k in compose_env if re.match(r"OAUTH2_PROXY_(USER_ID_CLAIM|OIDC_USER_CLAIM|USER_CLAIM|ALPHA_CONFIG|.*USER.*CLAIM)", k)]
    assert not env, f"compose env overrides the user claim: {env}"


def test_id_token_nonce_is_checked(cfg):
    assert cfg.get("insecure_oidc_skip_nonce") is False
