// Planned UI that does not exist yet. Each `it.todo` names the spec section it comes from;
// each `it.fails` asserts the intended behaviour and is EXPECTED to fail today, so it flips
// to a red "unexpectedly passed" the moment the feature lands and the marker must be removed.
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "@src/App";

function atPath(pathname: string) {
  vi.stubGlobal("location", { pathname, origin: "https://corroborate.test", assign: vi.fn() });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ user: "alice" }), { status: 200 })));
}

describe("change-request review UI (docs/design/03-contribution-and-review.md)", () => {
  it.fails("§3 CR state machine: /app/review lists open change requests", async () => {
    atPath("/app/review");
    render(<App />);
    expect(await screen.findByTestId("cr-list")).toBeInTheDocument();
  });
  it.todo("§3 CR state machine: a CR shows its state (draft/submitted/in review/merged/rejected) and legal transitions only");
  it.todo("§4 Automated validation: validation failures are shown on the CR before a reviewer sees it");
  it.todo("§6 Review checklist (graph): reviewer must tick every checklist item before Approve is enabled");
  it.todo("§5 Review routing: a CR is shown to its routed reviewers only");
  it.todo("§8 Locks, talk pages, forks: talk page thread renders under a CR");
});

describe("evidence pointer display (docs/design/02-evidence-pointers.md)", () => {
  it.fails("§2 Pointer anatomy: a pointer renders its source link, locator and pinned version", async () => {
    atPath("/app/pointer/demo");
    render(<App />);
    expect(await screen.findByTestId("pointer-locator")).toBeInTheDocument();
  });
  it.todo("§5 Resolution protocol: resolve returns the locator immediately, then verification status arrives via the job");
  it.todo("§6 Change detection: a changed pointer shows a 'changed' badge; a broken one shows 'withdrawn by source on DATE'");
  it.todo("§1/D3: the UI never offers a restore or cached copy of withdrawn source content");
  it.todo("§3 Anchor options (OD-1): quote anchor is shown only if OD-1 permits storing short quote text");
});

describe("authorization-gated views (docs/design/05-authorization-model.md, 04-security-and-threat-model.md)", () => {
  it.fails("§1 Model: a plain user does not see the moderation entry point", async () => {
    atPath("/app");
    render(<App />);
    await screen.findByTestId("logged-in-banner");
    // Today there is no nav at all; once there is one, this asserts an explicit, role-aware nav.
    expect(screen.getByRole("navigation")).toBeInTheDocument();
    expect(screen.queryByTestId("nav-moderation")).not.toBeInTheDocument();
  });
  it.todo("§1 Model: reviewer-only actions (approve/reject CR) are hidden for users without the reviewer relation");
  it.todo("§3 Testing: UI gating is cosmetic; server denial (403) renders an 'not permitted' state, never a blank page");
  it.todo("04 security: no token or role claim is ever read from or stored in browser storage");
});
