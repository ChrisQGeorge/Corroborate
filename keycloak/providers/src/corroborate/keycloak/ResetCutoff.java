package corroborate.keycloak;

import org.keycloak.common.util.Time;
import org.keycloak.models.UserModel;

/**
 * The per-account time before which reset links are dead, kept in the admin-only attribute {@code resetNotBefore}
 * (epoch seconds). A link is accepted while {@code issuedAt > resetNotBefore - TOLERANCE_SECONDS}.
 *
 * <p>The tolerance covers the time between signing a link and the event that reports the mail as sent. It stays below
 * the 30 s cooldown between two reset mails, so an earlier link never falls inside it. A password change stores a value
 * that much later than the change, so no link issued at or before the change passes. The value only ever grows.
 */
final class ResetCutoff {

    static final String ATTRIBUTE = "resetNotBefore";

    static final long TOLERANCE_SECONDS = 20;

    private ResetCutoff() {
    }

    static void resetSent(UserModel user, long sentAt) {
        raise(user, sentAt);
    }

    static void passwordChanged(UserModel user) {
        raise(user, Time.currentTimeSeconds() + TOLERANCE_SECONDS);
    }

    static boolean accepts(UserModel user, long issuedAt) {
        return issuedAt > current(user) - TOLERANCE_SECONDS;
    }

    private static void raise(UserModel user, long value) {
        if (value > current(user)) {
            user.setSingleAttribute(ATTRIBUTE, Long.toString(value));
        }
    }

    private static long current(UserModel user) {
        String value = user.getFirstAttribute(ATTRIBUTE);
        if (value == null || value.isBlank()) {
            return 0;
        }
        try {
            return Long.parseLong(value.trim());
        } catch (NumberFormatException e) {
            return Long.MAX_VALUE; // unreadable: refuse every link rather than accept an old one
        }
    }
}
