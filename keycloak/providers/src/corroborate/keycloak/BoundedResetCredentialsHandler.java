package corroborate.keycloak;

import java.util.Arrays;

import org.keycloak.TokenVerifier.Predicate;
import org.keycloak.authentication.actiontoken.ActionTokenContext;
import org.keycloak.authentication.actiontoken.ExplainedTokenVerificationException;
import org.keycloak.authentication.actiontoken.resetcred.ResetCredentialsActionToken;
import org.keycloak.authentication.actiontoken.resetcred.ResetCredentialsActionTokenHandler;
import org.keycloak.events.Errors;
import org.keycloak.models.UserModel;
import org.keycloak.services.messages.Messages;

/**
 * Replaces the built-in "reset-credentials" action token handler (same id, higher order) and adds one check: a link
 * issued before the account's cutoff (see {@link ResetCutoff}) is refused.
 */
public class BoundedResetCredentialsHandler extends ResetCredentialsActionTokenHandler {

    @Override
    public int order() {
        return 100;
    }

    @Override
    @SuppressWarnings("unchecked")
    public Predicate<? super ResetCredentialsActionToken>[] getVerifiers(
            ActionTokenContext<ResetCredentialsActionToken> context) {
        Predicate<? super ResetCredentialsActionToken>[] inherited = super.getVerifiers(context);
        Predicate<? super ResetCredentialsActionToken>[] all = Arrays.copyOf(inherited, inherited.length + 1);
        all[inherited.length] = (Predicate<ResetCredentialsActionToken>) token -> {
            UserModel user = context.getSession().users().getUserById(context.getRealm(), token.getUserId());
            if (user != null && (token.getIat() == null || !ResetCutoff.accepts(user, token.getIat()))) {
                throw new ExplainedTokenVerificationException(token, Errors.EXPIRED_CODE, Messages.EXPIRED_ACTION);
            }
            return true;
        };
        return all;
    }
}
