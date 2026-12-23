"""Static guards on the alert pipeline. Input: the repository files and, as for test_compose_networks.py, the rendered
compose configuration ($COMPOSE_RENDERED_DIR, else rendered here). tests/stack/test_alerts_live.py tests the behaviour.
"""
import re

import pytest
import yaml

from test_compose_networks import ROOT, cfg, env, rendered  # noqa: F401

SERVICES = ["victorialogs", "vmalert", "alertmanager"]
ALERTS = {"LoginFailuresAccount", "LoginFailuresIP", "LoginFailuresGlobal", "LoginLockout", "PrivilegedGrant",
          "MasterRealmLogin", "AuditConfigChanged"}
ALLOWED_FIELDS = {"alertname", "realmName", "userId", "ipAddress", "resourcePath", "count", "window"}
RULES = yaml.safe_load((ROOT / "alerting/rules.yml").read_text())["groups"]
TEMPLATE = (ROOT / "alerting/alertmanager.yml.tmpl").read_text()


@pytest.mark.parametrize("service", SERVICES)
def test_alert_services_are_pinned_hardened_and_publish_nothing(cfg, service):
    spec = cfg["services"][service]
    assert re.fullmatch(r"\S+:v[0-9.]+@sha256:[0-9a-f]{64}", spec["image"])
    assert spec["read_only"] is True and spec["cap_drop"] == ["ALL"]
    assert spec["security_opt"] == ["no-new-privileges:true"]
    assert spec["user"].split(":")[0] not in ("", "0", "root")
    assert not spec.get("ports")
    assert not [v for v in spec.get("volumes") or [] if "docker.sock" in v.get("source", "")]


def test_events_reach_the_log_store_and_sign_in_does_not_depend_on_it(cfg):
    keycloak = cfg["services"]["keycloak"]
    for wanted in ("--log=console,syslog", "--log-syslog-endpoint=victorialogs:1514", "--log-syslog-protocol=tcp",
                   "--log-syslog-counting-framing=true", "--log-syslog-async=true",
                   "--spi-events-listener--jboss-logging--success-level=info"):
        assert wanted in keycloak["command"], wanted
    assert not set(keycloak.get("depends_on") or {}) & set(SERVICES)


def test_events_are_kept_seven_days(cfg):
    assert "-retentionPeriod=7d" in cfg["services"]["victorialogs"]["command"]


def test_alert_mail_has_a_recipient(env, cfg):
    assert cfg["services"]["alertmanager"]["environment"]["ALERT_EMAIL_TO"]


@pytest.mark.parametrize("environment", ["staging", "prod"])
def test_deployed_overlays_require_the_recipient_and_tls(environment):
    text = (ROOT / f"docker-compose.{environment}.yml").read_text()
    assert "ALERT_EMAIL_TO: ${ALERT_EMAIL_TO:?" in text
    assert "ALERT_SMTP_REQUIRE_TLS" not in text, "the default (required) applies"
    assert "require_tls=${ALERT_SMTP_REQUIRE_TLS:-true}" in (ROOT / "alerting/start-alertmanager.sh").read_text()


def test_every_alert_has_one_rule_reading_only_event_records():
    rules = [rule for group in RULES for rule in group["rules"]]
    assert sorted(r["alert"] for r in rules) == sorted(ALERTS)
    for rule in rules:
        selections = rule["expr"].count('_msg:~"')
        assert 'msg_id:="org.keycloak.events"' in rule["expr"], rule["alert"]
        assert rule["expr"].count('_msg:~"^.?\\\\[org') == selections, f"{rule['alert']}: unanchored selection"
        assert set(rule["annotations"]) == {"count", "window"}


def test_mail_names_no_field_beyond_the_allowed_ones():
    used = set(re.findall(r"\.(?:Labels|CommonLabels|Annotations)\.(\w+)", TEMPLATE))
    assert used <= ALLOWED_FIELDS
    assert "html: ''" in TEMPLATE, "the default HTML part lists every label"
    for rule in (r for group in RULES for r in group["rules"]):
        read = set(re.findall(r"<(\w+)>", rule["expr"]))
        assert read <= ALLOWED_FIELDS, f"{rule['alert']} reads {read - ALLOWED_FIELDS}"


def test_master_hardening_keeps_the_event_log_listener():
    assert '"eventsListeners": ["jboss-logging"]' in (ROOT / "scripts/harden-master-realm.py").read_text()


def test_mail_says_when_and_where_to_look():
    assert ".StartsAt" in TEMPLATE and "docs/runbooks/incident-response.md" in TEMPLATE
