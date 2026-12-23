package corroborate.keycloak;

import org.keycloak.Config;
import org.keycloak.events.EventListenerProvider;
import org.keycloak.events.EventListenerProviderFactory;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionFactory;

/** Registers {@link AccountEventListener}; a realm enables it by naming it in {@code eventsListeners}. */
public class AccountEventListenerFactory implements EventListenerProviderFactory {

    public static final String ID = "corroborate-account-events";

    @Override
    public EventListenerProvider create(KeycloakSession session) {
        return new AccountEventListener(session);
    }

    @Override
    public void init(Config.Scope config) {
    }

    @Override
    public void postInit(KeycloakSessionFactory factory) {
    }

    @Override
    public void close() {
    }

    @Override
    public String getId() {
        return ID;
    }
}
