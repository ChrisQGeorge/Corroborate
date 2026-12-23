package corroborate.keycloak;

import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

import org.jboss.logging.Logger;
import org.keycloak.email.DefaultEmailSenderProviderFactory;
import org.keycloak.email.EmailException;
import org.keycloak.email.EmailSenderProvider;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionFactory;
import org.keycloak.models.RealmModel;
import org.keycloak.models.utils.KeycloakModelUtils;

/**
 * Replaces the built-in mail sender (same id, higher order). The mail requested by the public reset form is handed to a
 * background thread, so that the response does not wait for the mail server. All other mail is sent as before. A failed
 * background send is logged; the form's answer does not depend on it.
 */
public class DeferredResetMailProviderFactory extends DefaultEmailSenderProviderFactory {

    private static final Logger LOG = Logger.getLogger(DeferredResetMailProviderFactory.class);

    private static final String RESET_FORM = "/login-actions/reset-credentials";

    private final ThreadPoolExecutor queue = new ThreadPoolExecutor(2, 2, 0L, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(500), task -> {
                Thread thread = new Thread(task, "corroborate-reset-mail");
                thread.setDaemon(true);
                return thread;
            });

    @Override
    public int order() {
        return 100;
    }

    @Override
    public EmailSenderProvider create(KeycloakSession session) {
        EmailSenderProvider direct = super.create(session);
        return new EmailSenderProvider() {
            @Override
            public void send(Map<String, String> config, String address, String subject, String textBody,
                    String htmlBody) throws EmailException {
                if (fromResetForm(session)) {
                    defer(session, Map.copyOf(config), address, subject, textBody, htmlBody);
                } else {
                    direct.send(config, address, subject, textBody, htmlBody);
                }
            }

            @Override
            public void validate(Map<String, String> config) throws EmailException {
                direct.validate(config);
            }

            @Override
            @SuppressWarnings("removal")
            public boolean isAllowLegacyIdnConversion() {
                return direct.isAllowLegacyIdnConversion();
            }

            @Override
            public void close() {
                direct.close();
            }
        };
    }

    @Override
    public void close() {
        queue.shutdown();
        super.close();
    }

    private static boolean fromResetForm(KeycloakSession session) {
        return session.getContext().getHttpRequest() != null
                && session.getContext().getUri().getPath().endsWith(RESET_FORM);
    }

    private void defer(KeycloakSession session, Map<String, String> config, String address, String subject,
            String textBody, String htmlBody) {
        KeycloakSessionFactory factory = session.getKeycloakSessionFactory();
        String realmId = session.getContext().getRealm().getId();
        try {
            queue.execute(() -> deliver(factory, realmId, config, address, subject, textBody, htmlBody));
        } catch (RejectedExecutionException e) {
            LOG.errorf("reset mail not sent (realm %s): queue full", realmId);
        }
    }

    private void deliver(KeycloakSessionFactory factory, String realmId, Map<String, String> config, String address,
            String subject, String textBody, String htmlBody) {
        try {
            KeycloakModelUtils.runJobInTransaction(factory, job -> {
                RealmModel realm = job.realms().getRealm(realmId);
                job.getContext().setRealm(realm);
                try {
                    super.create(job).send(config, address, subject, textBody, htmlBody);
                } catch (EmailException e) {
                    LOG.errorf("reset mail not sent (realm %s): %s", realmId, e.getClass().getName());
                }
            });
        } catch (RuntimeException e) {
            LOG.errorf("reset mail not sent (realm %s): %s", realmId, e.getClass().getName());
        }
    }
}
