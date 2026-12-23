# Keycloak with the breached-password list. The image tag and digest here are the pin; bump them together with the
# version checks in tests/.
FROM quay.io/keycloak/keycloak:26.8.4@sha256:2fb894a2f22d48cecaf538fa7c552e6cbd8958dbd4f39f5c2718fbdf37778b17 AS keycloak

FROM keycloak
# 755, not 644: the mode also applies to the directory this creates, which must be searchable.
COPY --chmod=755 password-blacklists/common-passwords.txt /opt/keycloak/data/password-blacklists/common-passwords.txt
USER 1000
