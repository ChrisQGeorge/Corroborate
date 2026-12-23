package corroborate.keycloak;

import java.util.List;
import java.util.Map;
import java.util.Objects;

import org.jboss.logging.Logger;
import org.keycloak.authentication.AuthenticatorUtil;
import org.keycloak.email.EmailSenderProvider;
import org.keycloak.events.Details;
import org.keycloak.events.Event;
import org.keycloak.events.EventListenerProvider;
import org.keycloak.events.admin.AdminEvent;
import org.keycloak.events.admin.OperationType;
import org.keycloak.events.admin.ResourceType;
import org.keycloak.models.AbstractKeycloakTransaction;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.RealmModel;
import org.keycloak.models.RoleModel;
import org.keycloak.models.UserModel;
import org.keycloak.models.UserSessionModel;
import org.keycloak.models.credential.PasswordCredentialModel;
import org.keycloak.models.credential.WebAuthnCredentialModel;
import org.keycloak.models.utils.KeycloakModelUtils;
import org.keycloak.services.managers.AuthenticationManager;
import org.keycloak.services.managers.UserSessionManager;
import org.keycloak.sessions.AuthenticationSessionModel;

/**
 * Account rules that Keycloak has no setting for:
 * <ul>
 * <li>an email change is reported to the previous address;</li>
 * <li>a password change or reset ends every other session of the account;</li>
 * <li>a password change, or a newer reset request, retires earlier reset links;</li>
 * <li>an administrator giving an account the {@code privileged} role (directly, through a composite role or by group
 * membership) ends all of its sessions, so that a session made without a passkey does not gain the role;</li>
 * <li>a sign-in of a privileged account that no passkey was used for is ended at once. The authentication flows
 * already refuse it; this covers what does not pass through them (a mailed link or a login begun before the
 * grant).</li>
 * </ul>
 * No password, token or full address is logged.
 */
public class AccountEventListener implements EventListenerProvider {

    private static final Logger LOG = Logger.getLogger(AccountEventListener.class);

    private static final String SUBJECT = "The email address of your account was changed";

    /** Composed into the moderator and admin roles; the authentication flows require a passkey for its holders. */
    private static final String PRIVILEGED_ROLE = "privileged";

    /** Set on a user session that began with a passkey; later sign-ons through the session cookie rely on it. */
    private static final String PASSKEY_NOTE = "corroborate.passkey";

    private final KeycloakSession session;

    AccountEventListener(KeycloakSession session) {
        this.session = session;
    }

    @Override
    public void onEvent(Event event) {
        if (event.getType() == null || event.getUserId() == null) {
            return;
        }
        switch (event.getType()) {
            case LOGIN -> signedIn(event);
            case UPDATE_EMAIL, UPDATE_PROFILE -> emailChanged(event);
            case UPDATE_CREDENTIAL -> passwordChanged(event);
            case SEND_RESET_PASSWORD -> resetRequested(event);
            default -> { }
        }
    }

    @Override
    public void onEvent(AdminEvent event, boolean includeRepresentation) {
        if (event.getOperationType() != OperationType.CREATE
                || (event.getResourceType() != ResourceType.REALM_ROLE_MAPPING
                        && event.getResourceType() != ResourceType.GROUP_MEMBERSHIP)) {
            return;
        }
        String[] path = event.getResourcePath().split("/");
        if (path.length < 2 || !"users".equals(path[0])) {
            return;
        }
        RealmModel realm = session.realms().getRealm(event.getRealmId());
        UserModel user = session.users().getUserById(realm, path[1]);
        RoleModel privileged = realm.getRole(PRIVILEGED_ROLE);
        if (user == null || privileged == null || !user.hasRole(privileged)) {
            return;
        }
        session.sessions().getUserSessionsStream(realm, user).toList().forEach(s -> logout(realm, s));
        UserSessionManager offline = new UserSessionManager(session);
        session.sessions().getOfflineUserSessionsStream(realm, user).toList().forEach(offline::revokeOfflineUserSession);
    }

    @Override
    public void close() {
    }

    private void signedIn(Event event) {
        RealmModel realm = session.realms().getRealm(event.getRealmId());
        UserModel user = session.users().getUserById(realm, event.getUserId());
        RoleModel privileged = realm.getRole(PRIVILEGED_ROLE);
        UserSessionModel current = event.getSessionId() == null
                ? null : session.sessions().getUserSession(realm, event.getSessionId());
        if (current == null) {
            return;
        }
        AuthenticationSessionModel login = session.getContext().getAuthenticationSession();
        if (login != null && AuthenticatorUtil.getAuthnCredentials(login)
                .contains(WebAuthnCredentialModel.TYPE_PASSWORDLESS)) {
            current.setNote(PASSKEY_NOTE, "true");
        }
        if (user != null && privileged != null && user.hasRole(privileged) && current.getNote(PASSKEY_NOTE) == null) {
            LOG.warnf("ended a sign-in without a passkey by a privileged account (user %s)", user.getId());
            logout(realm, current);
        }
    }

    private void emailChanged(Event event) {
        String previous = detail(event, Details.PREVIOUS_EMAIL);
        String updated = detail(event, Details.UPDATED_EMAIL);
        if (previous == null || previous.isBlank() || Objects.equals(previous, updated)) {
            return;
        }
        RealmModel realm = session.realms().getRealm(event.getRealmId());
        String realmId = realm.getId();
        String name = realm.getDisplayName() == null ? realm.getName() : realm.getDisplayName();
        String text = "The email address of your " + name + " account was changed to " + mask(updated) + ".\n\n"
                + "If you did not make this change, contact the operator of this site.\n";
        // Sent only once the change is committed; a failure here cannot undo it.
        session.getTransactionManager().enlistAfterCompletion(new AbstractKeycloakTransaction() {
            @Override
            protected void commitImpl() {
                send(realmId, previous, text);
            }

            @Override
            protected void rollbackImpl() {
            }
        });
    }

    private void send(String realmId, String address, String text) {
        try {
            KeycloakModelUtils.runJobInTransaction(session.getKeycloakSessionFactory(), job -> {
                RealmModel realm = job.realms().getRealm(realmId);
                job.getContext().setRealm(realm);
                Map<String, String> smtp = realm.getSmtpConfig();
                try {
                    job.getProvider(EmailSenderProvider.class).send(smtp, address, SUBJECT, text, null);
                } catch (Exception e) {
                    LOG.errorf("email-change notice not sent (realm %s): %s", realmId, e.getClass().getName());
                }
            });
        } catch (RuntimeException e) {
            LOG.errorf("email-change notice not sent (realm %s): %s", realmId, e.getClass().getName());
        }
    }

    private void passwordChanged(Event event) {
        if (!PasswordCredentialModel.TYPE.equals(detail(event, Details.CREDENTIAL_TYPE))) {
            return;
        }
        RealmModel realm = session.realms().getRealm(event.getRealmId());
        UserModel user = session.users().getUserById(realm, event.getUserId());
        if (user == null) {
            return;
        }
        ResetCutoff.passwordChanged(user);
        // The session that made the change stays; the "sign out other devices" box on the form is not relied on.
        String keep = event.getSessionId() != null ? event.getSessionId() : detail(event, Details.CODE_ID);
        List<UserSessionModel> others = session.sessions().getUserSessionsStream(realm, user)
                .filter(s -> !s.getId().equals(keep))
                .toList();
        others.forEach(s -> logout(realm, s));
    }

    private void logout(RealmModel realm, UserSessionModel userSession) {
        AuthenticationManager.backchannelLogout(session, realm, userSession, session.getContext().getUri(),
                session.getContext().getConnection(), session.getContext().getHttpRequest().getHttpHeaders(), true);
    }

    private void resetRequested(Event event) {
        if (event.getError() != null) {
            return;
        }
        RealmModel realm = session.realms().getRealm(event.getRealmId());
        UserModel user = session.users().getUserById(realm, event.getUserId());
        if (user != null) {
            ResetCutoff.resetSent(user, event.getTime() / 1000);
        }
    }

    private static String detail(Event event, String key) {
        return event.getDetails() == null ? null : event.getDetails().get(key);
    }

    static String mask(String address) {
        if (address == null || address.isBlank()) {
            return "(none)";
        }
        int at = address.lastIndexOf('@');
        return at < 1 ? "***" : address.charAt(0) + "***" + address.substring(at);
    }
}
