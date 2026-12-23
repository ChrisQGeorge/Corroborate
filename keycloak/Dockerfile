# Keycloak with the account-event extension (providers/) and the breached-password list. The image tags and digests
# here are the pins; bump them together with the version checks in tests/. The extension is compiled against the jars of
# the same Keycloak image it runs in, so no build tool or dependency is downloaded.
FROM quay.io/keycloak/keycloak:26.8.4@sha256:2fb894a2f22d48cecaf538fa7c552e6cbd8958dbd4f39f5c2718fbdf37778b17 AS keycloak

FROM eclipse-temurin:21-jdk@sha256:a23dfdaf46f0fed2a5332565fe504fc02cfe0149ca68f6a58722ab96020cf68d AS build
COPY --from=keycloak /opt/keycloak/lib/lib /kc-lib
COPY providers /providers
RUN javac --release 21 -Xlint:all,-processing,-classfile,-serial -Werror -classpath "/kc-lib/main/*:/kc-lib/boot/*" -d /out \
      /providers/src/corroborate/keycloak/*.java \
 && cp -R /providers/META-INF /out/META-INF \
 && jar --create --file /corroborate-account-events.jar -C /out .

FROM keycloak
COPY --from=build --chmod=644 /corroborate-account-events.jar /opt/keycloak/providers/corroborate-account-events.jar
# 755, not 644: the mode also applies to the directory this creates, which must be searchable.
COPY --chmod=755 password-blacklists/common-passwords.txt /opt/keycloak/data/password-blacklists/common-passwords.txt
USER 1000
