import { useEffect, useState } from "react";

// Auth is a cookie session owned by oauth2-proxy at the edge. This SPA never sees a token.
const LOGIN_URL = "/oauth2/start?rd=/app";

// Logout chain: proxy sign_out clears the oauth2-proxy session, then rd sends the
// browser to Keycloak end_session so the KC SSO session ends too. The oauth2-proxy config
// (backend-logout-url with {id_token}) may also do this server-side; if it does, the rd is harmless.
// NOTE: if the committed oauth2-proxy/ config defines a different chain, adapt here.
function logoutUrl(): string {
  const origin = window.location.origin;
  const kc =
    `${origin}/auth/realms/corroborate/protocol/openid-connect/logout` +
    `?client_id=corroborate-web&post_logout_redirect_uri=${encodeURIComponent(origin + "/")}`;
  return `/oauth2/sign_out?rd=${encodeURIComponent(kc)}`;
}

function Landing() {
  return (
    <main>
      <h1 data-testid="landing-title">Corroborate</h1>
      <p>Corroborate claims against evidence, together.</p>
      <p className="actions">
        <a className="btn" data-testid="login-link" href={LOGIN_URL}>Log in</a>
        <a className="btn secondary" data-testid="register-link" href={LOGIN_URL}>Register</a>
      </p>
    </main>
  );
}

type State = { kind: "loading" } | { kind: "ok"; name: string } | { kind: "error" };

// Keycloak's account console: lists the signed-in devices and ends all of their sessions. Application sessions end at
// their next refresh.
// The referrer parameters give the console a link back to the application.
function sessionsUrl(): string {
  const back = encodeURIComponent(window.location.origin + "/app");
  return `/auth/realms/corroborate/account/account-security/device-activity?referrer=corroborate-web&referrer_uri=${back}`;
}

function AppPage() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const ctl = new AbortController();
    fetch("/api/me", {
      credentials: "same-origin",
      headers: { "X-Requested-With": "corroborate-web", Accept: "application/json" },
      redirect: "manual",
      signal: ctl.signal,
    })
      .then(async (r) => {
        if (r.status === 401 || r.type === "opaqueredirect") {
          window.location.assign(LOGIN_URL);
          return;
        }
        if (!r.ok) throw new Error(String(r.status));
        const body = (await r.json()) as { user?: unknown };
        setState({ kind: "ok", name: String(body.user) });
      })
      .catch((e: unknown) => {
        if (!(e instanceof Error && e.name === "AbortError")) setState({ kind: "error" });
      });
    return () => ctl.abort();
  }, []);

  if (state.kind === "loading") return <main><p data-testid="loading">Loading…</p></main>;
  if (state.kind === "error")
    return <main><p data-testid="error">Something went wrong. Try reloading.</p></main>;
  return (
    <main>
      <p data-testid="logged-in-banner">{`Corroborate — you are logged in as ${state.name}`}</p>
      <p>
        <a data-testid="sessions-link" href={sessionsUrl()}>Signed-in devices</a>
      </p>
      <button data-testid="logout-button" onClick={() => window.location.assign(logoutUrl())}>
        Log out
      </button>
    </main>
  );
}

export function App() {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  return path === "/app" ? <AppPage /> : <Landing />;
}
