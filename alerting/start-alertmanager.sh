#!/bin/sh
# Entrypoint of the alertmanager service: renders the configuration from the environment into tmpfs, then starts.
# The SMTP password is never copied: the configuration points at the secret file.
set -eu

# Values are placed inside double-quoted YAML through sed, so anything that could end either is refused.
for name in SMTP_HOST SMTP_PORT SMTP_FROM SMTP_USER EMAIL_TO; do
  eval "value=\${ALERT_$name:-}"
  case "$value" in
    *[\"\\\|\&\ ]*) echo "ALERT_$name holds a character that is not accepted" >&2; exit 1 ;;
  esac
done
: "${ALERT_SMTP_HOST:?}" "${ALERT_SMTP_PORT:?}" "${ALERT_SMTP_FROM:?}" "${ALERT_EMAIL_TO:?}"

require_tls=${ALERT_SMTP_REQUIRE_TLS:-true}
implicit_tls=false
if [ "${ALERT_SMTP_SSL:-}" = true ]; then
  implicit_tls=true
  require_tls=false   # the connection is TLS from the start, so there is no STARTTLS to require
fi
auth=/tmp/auth.yml
: > "$auth"
if [ "${ALERT_SMTP_AUTH:-}" = true ]; then
  printf '  smtp_auth_username: "%s"\n  smtp_auth_password_file: /run/secrets/smtp_password\n' \
    "${ALERT_SMTP_USER:-}" > "$auth"
fi

sed -e "s|@SMTP_HOST@|$ALERT_SMTP_HOST|" -e "s|@SMTP_PORT@|$ALERT_SMTP_PORT|" -e "s|@SMTP_FROM@|$ALERT_SMTP_FROM|" \
    -e "s|@EMAIL_TO@|$ALERT_EMAIL_TO|" -e "s|@REQUIRE_TLS@|$require_tls|" -e "s|@IMPLICIT_TLS@|$implicit_tls|" \
    -e "/^@AUTH@\$/{r $auth" -e 'd}' /etc/alertmanager/alertmanager.yml.tmpl > /tmp/alertmanager.yml

exec /bin/alertmanager --config.file=/tmp/alertmanager.yml --storage.path=/tmp/data --cluster.listen-address=
