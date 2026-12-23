import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "@src/App";

// jsdom's window.location is not spy-able, so swap it for a plain object per test.
function stubLocation(pathname: string) {
  const loc = { pathname, origin: "https://corroborate.test", assign: vi.fn() };
  vi.stubGlobal("location", loc);
  return loc;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("landing page (/)", () => {
  beforeEach(() => stubLocation("/"));

  it("shows the title and both entry links pointing at the oauth2-proxy start URL", () => {
    render(<App />);
    expect(screen.getByTestId("landing-title")).toHaveTextContent("Corroborate");
    for (const id of ["login-link", "register-link"]) {
      expect(screen.getByTestId(id)).toHaveAttribute("href", "/oauth2/start?rd=/app");
    }
  });

  it("does not call the API (no token or session handling on the landing page)", () => {
    const f = vi.fn();
    vi.stubGlobal("fetch", f);
    render(<App />);
    expect(f).not.toHaveBeenCalled();
  });
});

describe("app page (/app)", () => {
  it("treats a trailing slash as the same route", async () => {
    stubLocation("/app/");
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    render(<App />);
    expect(screen.getByTestId("loading")).toBeInTheDocument();
  });

  it("calls /api/me with same-origin credentials, the CSRF header and manual redirects", async () => {
    stubLocation("/app");
    const f = vi.fn().mockResolvedValue(new Response(JSON.stringify({ user: "alice" }), { status: 200 }));
    vi.stubGlobal("fetch", f);
    render(<App />);
    await screen.findByTestId("logged-in-banner");
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/me");
    expect(init.credentials).toBe("same-origin");
    expect(init.redirect).toBe("manual");
    expect(init.headers["X-Requested-With"]).toBe("corroborate-web");
  });

  it("shows the user name on success", async () => {
    stubLocation("/app");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ user: "alice" }), { status: 200 })));
    render(<App />);
    expect(await screen.findByTestId("logged-in-banner")).toHaveTextContent("you are logged in as alice");
  });

  it("links to the account console's signed-in devices screen", async () => {
    stubLocation("/app");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ user: "alice" }), { status: 200 })));
    render(<App />);
    expect(await screen.findByTestId("sessions-link")).toHaveAttribute(
      "href",
      `/auth/realms/corroborate/account/account-security/device-activity?referrer=corroborate-web&referrer_uri=${encodeURIComponent(window.location.origin + "/app")}`,
    );
  });

  it("redirects to login on 401", async () => {
    const loc = stubLocation("/app");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 401 })));
    render(<App />);
    await waitFor(() => expect(loc.assign).toHaveBeenCalledWith("/oauth2/start?rd=/app"));
  });

  it("redirects to login on an opaque redirect (expired proxy session)", async () => {
    const loc = stubLocation("/app");
    const r = { status: 0, type: "opaqueredirect", ok: false } as unknown as Response;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(r));
    render(<App />);
    await waitFor(() => expect(loc.assign).toHaveBeenCalledWith("/oauth2/start?rd=/app"));
  });

  it("shows a generic error on 500 and on network failure, without leaking details", async () => {
    stubLocation("/app");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("db password=hunter2", { status: 500 })));
    const { unmount } = render(<App />);
    const el = await screen.findByTestId("error");
    expect(el).not.toHaveTextContent("hunter2");
    unmount();

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
    render(<App />);
    expect(await screen.findByTestId("error")).toBeInTheDocument();
  });

  it("aborts the request on unmount and does not show an error for it", async () => {
    stubLocation("/app");
    let signal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn((_u: string, init: RequestInit) => {
        signal = init.signal ?? undefined;
        return new Promise((_res, rej) =>
          signal?.addEventListener("abort", () => rej(Object.assign(new Error("a"), { name: "AbortError" }))),
        );
      }),
    );
    const { unmount } = render(<App />);
    unmount();
    expect(signal?.aborted).toBe(true);
  });

  it("logout chains oauth2-proxy sign_out into the Keycloak end_session URL", async () => {
    const loc = stubLocation("/app");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ user: "alice" }), { status: 200 })));
    render(<App />);
    fireEvent.click(await screen.findByTestId("logout-button"));
    const target = loc.assign.mock.calls[0][0] as string;
    expect(target.startsWith("/oauth2/sign_out?rd=")).toBe(true);
    const kc = decodeURIComponent(target.slice("/oauth2/sign_out?rd=".length));
    expect(kc).toContain("https://corroborate.test/auth/realms/corroborate/protocol/openid-connect/logout");
    expect(kc).toContain("client_id=corroborate-web");
    expect(decodeURIComponent(kc.split("post_logout_redirect_uri=")[1])).toBe("https://corroborate.test/");
  });
});
