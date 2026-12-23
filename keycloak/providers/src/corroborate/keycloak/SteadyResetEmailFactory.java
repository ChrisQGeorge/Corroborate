package corroborate.keycloak;

import org.keycloak.authentication.AuthenticationFlowContext;
import org.keycloak.authentication.authenticators.resetcred.ResetCredentialEmail;
import org.keycloak.models.AbstractKeycloakTransaction;

/**
 * Replaces the built-in "reset-credential-email" step (same id, higher order). The step takes at least a fixed time, so
 * that the work done for one kind of request does not show in the response time.
 */
public class SteadyResetEmailFactory extends ResetCredentialEmail {

    static final long FLOOR_MILLIS = 200;

    @Override
    public int order() {
        return 100;
    }

    @Override
    public void authenticate(AuthenticationFlowContext context) {
        long end = System.nanoTime() + FLOOR_MILLIS * 1_000_000;
        // Waited out after the database commit, so that the writes made for one kind of request are covered too.
        context.getSession().getTransactionManager().enlistAfterCompletion(new AbstractKeycloakTransaction() {
            @Override
            protected void commitImpl() {
                sleepUntil(end);
            }

            @Override
            protected void rollbackImpl() {
                sleepUntil(end);
            }
        });
        super.authenticate(context);
    }

    private static void sleepUntil(long end) {
        long left = (end - System.nanoTime()) / 1_000_000;
        if (left > 0) {
            try {
                Thread.sleep(left);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
    }
}
