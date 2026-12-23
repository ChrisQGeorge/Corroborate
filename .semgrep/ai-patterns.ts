declare const el: HTMLElement;
declare const token: string;
declare const html: string;
declare const DOMPurify: { sanitize(s: string): string };

// ruleid: air-19-token-in-web-storage
localStorage.setItem("access_token", token);
// ruleid: air-19-token-in-web-storage
sessionStorage.setItem("jwt", token);
// ok: air-19-token-in-web-storage
localStorage.setItem("theme", "dark");

// ruleid: air-19-dangerous-html-nonliteral
el.innerHTML = html;
// ok: air-19-dangerous-html-nonliteral
el.innerHTML = "<b>static</b>";

// ruleid: air-04-fetch-credentials-wildcard
fetch("https://other.example/api", { credentials: "include" });
// ok: air-04-fetch-credentials-wildcard
fetch("/api/me", { credentials: "include" });
