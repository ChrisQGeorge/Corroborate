package corroborate.keycloak;

import org.keycloak.authentication.RequiredActionContext;
import org.keycloak.authentication.requiredactions.UpdateEmail;

/**
 * Replaces the built-in "UPDATE_EMAIL" action (same id, higher order). The built-in one forces the email form on every
 * sign-in while a change awaits confirmation, so a mistyped new address blocks the account. The pending change stays
 * confirmable by its link; signing in with the unchanged account no longer depends on it.
 */
public class OptionalEmailChangeFactory extends UpdateEmail {

    @Override
    public int order() {
        return 100;
    }

    @Override
    public void evaluateTriggers(RequiredActionContext context) {
        // Intentionally empty: an unconfirmed change asks nothing of the next sign-in.
    }
}
