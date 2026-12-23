#!/usr/bin/env python3
"""Normalise scanner JSON -> markdown table: finding | where | installed | FIXED-IN | suggested action.
Usage: summarize.py <tool> <json> --fail-on HIGH --title T.  Exit 1 if any finding >= fail-on, 2 on unreadable input."""
import json, sys, argparse

ORDER = {"UNKNOWN": 0, "INFO": 0, "LOW": 1, "MEDIUM": 2, "MODERATE": 2, "HIGH": 3, "CRITICAL": 4, "ERROR": 3, "WARNING": 2, "NOTE": 1}
def sev(s): return (s or "UNKNOWN").upper()

# A finding is (id, severity, where, installed, fixed, action)
def bump(pkg, fixed, ecosystem):
    if fixed and fixed not in ("", "-", "none"):
        return f"Bump `{pkg}` to >= {fixed}" + (" (edit requirements.in, recompile requirements.txt)" if ecosystem == "pip" else " (npm install %s@%s, commit the lockfile)" % (pkg, fixed) if ecosystem == "npm" else "")
    return f"No fixed release known: pin away from `{pkg}`, mitigate at the edge (Caddy/oauth2-proxy), or accept with a dated .trivyignore entry (reason + expiry)"

# A report of the wrong shape (an error object, a truncated or empty document) must never read as "no findings".
def need(cond, what):
    if not cond:
        raise ValueError(what)

def listed(d, key):
    need(isinstance(d, dict) and "error" not in d and isinstance(d.get(key), list), f"no `{key}` list: not a scan report")
    return d[key]

def load(p):
    with open(p) as f:
        return json.load(f)

def trivy(d):
    need(isinstance(d, dict) and "SchemaVersion" in d, "not a trivy report")
    out = []
    for r in d.get("Results") or []:
        for v in r.get("Vulnerabilities") or []:
            fx = v.get("FixedVersion", "")
            act = bump(v["PkgName"], fx.split(",")[0].strip(), "os") if fx else "No fix in this base yet: rebuild on a newer pinned base digest, or accept with a dated ignore"
            if fx and r.get("Class") == "os-pkgs": act = f"Rebuild on a base image that ships {v['PkgName']} {fx} (refresh the pinned digest)"
            elif fx and r.get("Type") in ("gobinary", "jar", "node-pkg", "rust-binary"): act = f"Vendored in the image ({r.get('Type')}, {r.get('Target','')}): move the pin to an upstream release rebuilt with {v['PkgName']} >= {fx.split(',')[0].strip()}"
            out.append((v["VulnerabilityID"], sev(v.get("Severity")), f"{d.get('ArtifactName','')} :: {r.get('Target','')}", v.get("InstalledVersion", ""), fx or "-", act))
        for m in r.get("Misconfigurations") or []:
            out.append((m.get("ID", ""), sev(m.get("Severity")), f"{d.get('ArtifactName','')} :: {r.get('Target','')}", "-", "-", m.get("Resolution") or m.get("Message", "")))
    return out

def osv(d):
    out = []
    for res in listed(d, "results"):
        src = res.get("source", {}).get("path", "")
        for pk in res.get("packages") or []:
            p = pk["package"]
            groups = {}
            for g in pk.get("groups") or []:
                for i in g.get("ids", []): groups[i] = g.get("max_severity", "")
            for v in pk.get("vulnerabilities") or []:
                fixed = ""
                for a in v.get("affected") or []:
                    for rg in a.get("ranges") or []:
                        for e in rg.get("events") or []:
                            if "fixed" in e: fixed = fixed or e["fixed"]
                ds = (v.get("database_specific") or {}).get("severity", "")
                score = groups.get(v["id"], "")
                s = ds.upper() if ds else ""
                if not s and score:
                    try:
                        x = float(score); s = "CRITICAL" if x >= 9 else "HIGH" if x >= 7 else "MEDIUM" if x >= 4 else "LOW"
                    except ValueError: s = ""
                eco = "pip" if p.get("ecosystem") == "PyPI" else "npm" if p.get("ecosystem") == "npm" else ""
                out.append((v["id"], sev(s) if s else "UNKNOWN", src, p["version"] and f"{p['name']} {p['version']}", fixed or "-", bump(p["name"], fixed, eco)))
    return out

def pip_audit(d):
    out = []
    deps = listed(d, "dependencies")
    need(deps, "no dependency was audited")
    for dep in deps:
        need("skip_reason" not in dep, f"not audited: {dep.get('name')}: {dep.get('skip_reason')}")
        for v in dep.get("vulns") or []:
            fx = ",".join(v.get("fix_versions") or [])
            # pip-audit carries no severity: treat every advisory as HIGH (conservative) unless an alias says otherwise
            out.append((v["id"], "HIGH", "api/requirements.txt", f"{dep['name']} {dep['version']}", fx or "-", bump(dep["name"], (v.get("fix_versions") or [""])[-1], "pip")))
    return out

def npm_audit(d):
    out = []
    need(isinstance(d, dict) and "error" not in d and isinstance(d.get("vulnerabilities"), dict), "not an npm audit report")
    total = ((d.get("metadata") or {}).get("dependencies") or {}).get("total")
    need(isinstance(total, int) and total > 0, "no dependency was audited")
    for name, v in d["vulnerabilities"].items():
        fx = v.get("fixAvailable")
        fixed = ""
        act = ""
        if isinstance(fx, dict):
            fixed = f"{fx.get('name')}@{fx.get('version')}"
            act = f"npm install {fixed}" + (" (SEMVER-MAJOR: review the changelog)" if fx.get("isSemVerMajor") else "")
        elif fx is True:
            act = "npm audit fix (non-breaking)"
        else:
            act = "No fix available: replace the dependency or accept with an expiry"
        via = [x["title"] if isinstance(x, dict) else f"via {x}" for x in v.get("via", [])]
        out.append(("; ".join(via)[:120] or name, sev(v.get("severity")), "web/package-lock.json", f"{name} {v.get('range','')}", fixed or "-", act))
    return out

def hadolint(d):
    need(isinstance(d, list), "not a hadolint report")
    lvl = {"error": "HIGH", "warning": "MEDIUM", "info": "LOW", "style": "LOW"}
    return [(x["code"], lvl.get(x.get("level"), "LOW"), f"{x['file']}:{x['line']}", "-", "-", f"{x['message']} (https://github.com/hadolint/hadolint/wiki/{x['code']})") for x in d]

def gitleaks(d):
    need(isinstance(d, list) and all(isinstance(x, dict) and x.get("RuleID") for x in d), "not a gitleaks report")
    return [(x.get("RuleID", ""), "CRITICAL", f"{x.get('File')}:{x.get('StartLine')} @ {str(x.get('Commit',''))[:8]}", "-", "-",
             "Rotate the credential first, then remove it from history; if it is a clearly fake example add it to .gitleaks.toml allowlist with a comment") for x in d]

def sast(d, key):
    out = []
    if key == "semgrep":
        results = listed(d, "results")
        need(isinstance(d.get("errors"), list) and (d.get("paths") or {}).get("scanned"), "semgrep scanned nothing")
        fatal = [x for x in d["errors"] if x.get("level") != "warn"]
        need(not fatal, f"semgrep reported {len(fatal)} error(s): {str(fatal[:1])[:200]}")
        for r in results:
            e = r.get("extra", {})
            fixv = e.get("fix") or ""
            out.append((r["check_id"].split(".")[-1], {"ERROR": "HIGH", "WARNING": "MEDIUM", "INFO": "LOW"}.get(e.get("severity"), "LOW"), f"{r['path']}:{r['start']['line']}", "-", "-", (e.get("message", "")[:160]) + (f" Autofix: {fixv}" if fixv else "")))
    else:
        results = listed(d, "results")
        if key == "bandit":
            need(d.get("errors") == [], f"bandit could not check every file: {str(d.get('errors'))[:200]}")
            need(((d.get("metrics") or {}).get("_totals") or {}).get("loc", 0) > 0, "bandit scanned no code")
        else:
            need(key in ("ruff", "mypy", "eslint"), f"unknown tool {key}")
        for r in results:
            out.append((r["test_id"] + " " + r["test_name"], sev(r.get("issue_severity")), f"{r['filename']}:{r['line_number']}", "-", "-", r["issue_text"][:160] + f" ({r.get('more_info','')})"))
    return out

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("tool"); ap.add_argument("json"); ap.add_argument("--fail-on", default="HIGH"); ap.add_argument("--title", default="")
    a = ap.parse_args()
    try:
        d = load(a.json)
        t = a.tool
        parse = {"trivy": trivy, "osv": osv, "pip-audit": pip_audit, "npm-audit": npm_audit, "hadolint": hadolint, "gitleaks": gitleaks}.get(t) or (lambda x: sast(x, t))
        rows = parse(d)
        th = ORDER[a.fail_on.upper()]
    except Exception as e:
        print(f"### {a.title}\n\n**ERROR**: could not use `{a.json}`: {type(e).__name__}: {e}"); return 2
    rows.sort(key=lambda r: -ORDER.get(r[1], 0))
    bad = [r for r in rows if ORDER.get(r[1], 0) >= th]
    print(f"### {a.title}: {len(rows)} finding(s), {len(bad)} at or above {a.fail_on.upper()}\n")
    if rows:
        print("| Finding | Severity | Where | Installed | FIXED-IN | Suggested action |\n|---|---|---|---|---|---|")
        for r in rows[:200]:
            print("| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in r) + " |")
        if len(rows) > 200: print(f"\n_{len(rows)-200} more rows truncated; full JSON in the scan output dir._")
    print()
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
