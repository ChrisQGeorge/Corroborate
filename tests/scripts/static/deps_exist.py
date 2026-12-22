#!/usr/bin/env python3
"""deps-exist: hallucinated / slopsquatted dependency gate (AIR-01). Stdlib only; run as `python -I`.

For each dependency in api/requirements*.txt, tests/api/requirements-test.txt, web/package.json, web/package-lock.json:
  FAIL: name 404s on the registry; git/url dependency (bypasses the registry); bad/expired allowlist entry.
  WARN: first release < 90 days, single release, < 3 releases, no source repo link, npm < 500 weekly downloads,
        within edit distance 1-2 of a much more popular name (bundled lists in deps/), unpinned in a .txt requirements file.
Exit: 0 clean (WARNs allowed unless --strict), 1 findings, 2 tool error (registry unreachable etc.).
Mock the registry offline with --fixture FILE.json: {"pypi": {"name": <pypi json or null>}, "npm": {"name": <packument or null>, ...}}
(null or missing = 404).
"""
import argparse, concurrent.futures as cf, datetime as dt, json, os, re, sys, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS_NEW = 90
MIN_RELEASES = 3
MIN_NPM_WEEKLY = 500
SOURCES = [("api/requirements.txt", "pypi"), ("api/requirements.in", "pypi"), ("tests/api/requirements-test.txt", "pypi"),
           ("web/package.json", "npm"), ("web/package-lock.json", "npm-lock")]
REPO_HINT = re.compile(r"(github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|sr\.ht|git\.|/src/|/repo)", re.I)


class ToolError(Exception):
    pass


def norm_py(n):
    return re.sub(r"[-_.]+", "-", n).lower()


# ---------- parsing ----------
def parse_requirements(path, root):
    """Yield (name, kind, spec_line). kind: ok | unpinned | url."""
    out = []
    for raw in open(path, encoding="utf-8"):
        line = raw.split(" #")[0].strip() if " #" in raw else raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-r", "-c", "--requirement", "--constraint")):
            ref = line.split(None, 1)[1] if " " in line else ""
            ref = os.path.normpath(os.path.join(os.path.dirname(path), ref))
            if os.path.isfile(ref) and os.path.realpath(ref).startswith(os.path.realpath(root)):
                out += parse_requirements(ref, root)
            continue
        if line.startswith("-"):
            if line.startswith(("-e", "--editable")):
                out.append((line, "url", line))
            continue
        if re.match(r"^(git\+|https?://|file:|[a-z]+\+[a-z]+://)", line):
            out.append((line, "url", line)); continue
        line = line.split(";")[0].strip()
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$", line)
        if not m:
            continue
        name, rest = m.group(1), m.group(3).strip()
        if rest.startswith("@"):
            out.append((name, "url", line)); continue
        kind = "ok" if re.search(r"(==|===)\s*[^\s,*]+$", rest) and "*" not in rest else "unpinned"
        out.append((name, kind, line))
    return out


def parse_package_json(path):
    d = json.load(open(path, encoding="utf-8"))
    out = []
    for sect in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        for name, spec in (d.get(sect) or {}).items():
            spec = str(spec)
            if re.match(r"^(git|github:|gitlab:|bitbucket:|https?:|file:|link:)|^[\w.-]+/[\w.-]+(#.*)?$", spec):
                out.append((name, "url", f"{name}@{spec}"))
            elif spec.startswith("npm:"):
                out.append((spec[4:].rsplit("@", 1)[0] if spec.count("@") else spec[4:], "ok", f"{name}@{spec}"))
            else:
                out.append((name, "ok", f"{name}@{spec}"))
    return out


def parse_package_lock(path):
    d = json.load(open(path, encoding="utf-8"))
    out = []
    for key, meta in (d.get("packages") or {}).items():
        if not key or "node_modules/" not in key or meta.get("link"):
            continue
        name = meta.get("name") or key.rsplit("node_modules/", 1)[1]
        res = meta.get("resolved", "")
        if res and not res.startswith("https://registry.npmjs.org/"):
            out.append((name, "url", f"{name} resolved {res}"))
        else:
            out.append((name, "ok", f"{name}@{meta.get('version', '?')}"))
    if not out:  # lockfile v1
        def walk(deps):
            for name, meta in (deps or {}).items():
                res = meta.get("resolved", "")
                out.append((name, "url" if res and not res.startswith("https://registry.npmjs.org/") else "ok", f"{name}@{meta.get('version', '?')}"))
                walk(meta.get("dependencies"))
        walk(d.get("dependencies"))
    return out


# ---------- registry ----------
class Registry:
    def __init__(self, fixture=None):
        self.fixture = json.load(open(fixture)) if fixture else None

    def _get(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": "corroborate-deps-exist/1", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise ToolError(f"{url}: HTTP {e.code}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ToolError(f"{url}: {e}")

    def pypi(self, name):
        if self.fixture is not None:
            return self.fixture.get("pypi", {}).get(name) or self.fixture.get("pypi", {}).get(norm_py(name))
        return self._get(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")

    def npm(self, name):
        if self.fixture is not None:
            return self.fixture.get("npm", {}).get(name)
        return self._get("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@").replace("%40", "@"))

    def npm_weekly(self, name):
        if self.fixture is not None:
            return (self.fixture.get("npm_downloads") or {}).get(name)
        try:
            d = self._get("https://api.npmjs.org/downloads/point/last-week/" + urllib.parse.quote(name, safe="@"))
        except ToolError:
            return None
        return d.get("downloads") if d else None


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)


def pypi_facts(d, now):
    times = [ts(f["upload_time_iso_8601"]) for files in (d.get("releases") or {}).values() for f in files if f.get("upload_time_iso_8601")]
    info = d.get("info") or {}
    urls = list((info.get("project_urls") or {}).values()) + [info.get("home_page") or ""]
    repo = any(REPO_HINT.search(u or "") for u in urls)
    return {"first": min(times) if times else None, "releases": len([r for r, f in (d.get("releases") or {}).items() if f]), "repo": repo, "downloads": None}


def npm_facts(d, now):
    t = d.get("time") or {}
    created = ts(t["created"]) if t.get("created") else None
    repo = d.get("repository")
    repo = bool(repo and (repo.get("url") if isinstance(repo, dict) else repo)) or bool(REPO_HINT.search(d.get("homepage") or ""))
    return {"first": created, "releases": len(d.get("versions") or {}), "repo": repo}


# ---------- typosquat ----------
def lev(a, b, cap=2):
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def load_popular(fn):
    p = os.path.join(HERE, "deps", fn)
    if not os.path.isfile(p):
        return None
    names = set()
    for line in open(p):
        if not line.startswith("#"):
            names.update(line.split())
    return names


def typosquat(name, popular, eco):
    n = norm_py(name) if eco == "pypi" else name.lower()
    if n in popular:
        return None
    for p in sorted(popular):
        d = lev(n, p)
        if (d == 1 and len(n) >= 4) or (d == 2 and len(n) >= 6 and len(p) >= 6):
            return p
    return None


# ---------- allowlist ----------
def load_allowlist(path, today):
    entries, errs = {}, []
    if not os.path.isfile(path):
        return entries, errs
    for line in open(path, encoding="utf-8"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^\s*([a-z*-]+):(\S+)\s+#.*reason:.+expires:\s*(\d{4}-\d{2}-\d{2})", line)
        if not m:
            errs.append(f"allowlist entry lacks 'reason:' + 'expires: YYYY-MM-DD' (or bad form <check>:<name>): {line.strip()}")
        elif m.group(3) < today:
            errs.append(f"allowlist entry EXPIRED ({m.group(3)}): {line.strip()}")
        else:
            entries[(m.group(1), m.group(2).lower())] = m.group(3)
    return entries, errs


# ---------- main ----------
def check(root, reg, now, allow, popular_py, popular_npm, only=None):
    deps = {}  # (eco, name) -> list of (source, kind, spec)
    for rel, eco in SOURCES:
        path = os.path.join(root, rel)
        if only and rel not in only or not os.path.isfile(path):
            continue
        items = parse_requirements(path, root) if eco == "pypi" else parse_package_json(path) if eco == "npm" else parse_package_lock(path)
        for name, kind, spec in items:
            if kind == "unpinned" and rel.endswith(".in"):
                kind = "ok"  # .in files are unpinned by design; the compiled .txt carries the pins
            deps.setdefault(("pypi" if eco == "pypi" else "npm", name), []).append((rel, kind, spec))
    findings = []  # (level, check, eco, name, msg)

    def add(level, chk, eco, name, msg):
        key = norm_py(name) if eco == "pypi" else name.lower()
        if chk not in ("missing",) and any((c, key) in allow for c in (chk, "*")):
            return
        findings.append((level, chk, eco, name, msg))

    def one(item):
        (eco, name), uses = item
        out = []
        for rel, kind, spec in uses:
            if kind == "url":
                out.append(("FAIL", "url", f"git/url dependency bypasses the registry ({rel}: {spec})"))
            elif kind == "unpinned":
                out.append(("WARN", "unpinned", f"unpinned requirement ({rel}: {spec})"))
        if any(k == "url" for _, k, _ in uses) and not any(k != "url" for _, k, _ in uses):
            return item, out, "skip"
        d = reg.pypi(name) if eco == "pypi" else reg.npm(name)
        return item, out, d

    results = []
    with cf.ThreadPoolExecutor(max_workers=1 if reg.fixture is not None else 8) as ex:
        for r in ex.map(one, sorted(deps.items())):
            results.append(r)
    for (item, out, d) in results:
        (eco, name), uses = item
        for lvl, chk, msg in out:
            add(lvl, chk, eco, name, msg)
        if d == "skip":
            continue
        if d is None:
            add("FAIL", "missing", eco, name, f"{name!r} does not exist on {'PyPI' if eco == 'pypi' else 'the npm registry'} (404): hallucinated or deleted. Used in: {', '.join(sorted({u[0] for u in uses}))}")
            continue
        f = pypi_facts(d, now) if eco == "pypi" else npm_facts(d, now)
        if f["first"] and (now - f["first"]).days < DAYS_NEW:
            add("WARN", "new", eco, name, f"first release only {(now - f['first']).days} days ago ({f['first'].date()})")
        if f["releases"] == 1:
            add("WARN", "single-release", eco, name, "only one release ever published")
        elif f["releases"] < MIN_RELEASES:
            add("WARN", "few-releases", eco, name, f"only {f['releases']} releases")
        if not f["repo"]:
            add("WARN", "no-repo", eco, name, "no source repository link in registry metadata")
        if eco == "npm":
            wk = reg.npm_weekly(name)
            if wk is not None and wk < MIN_NPM_WEEKLY:
                add("WARN", "low-downloads", eco, name, f"{wk} npm downloads last week (< {MIN_NPM_WEEKLY})")
        pop = popular_py if eco == "pypi" else popular_npm
        if pop:
            t = typosquat(name, pop, eco)
            if t:
                add("WARN", "typosquat", eco, name, f"name within edit distance 2 of popular package {t!r}")
    return deps, findings, (popular_py is None or popular_npm is None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=os.path.abspath(os.path.join(HERE, "../../..")))
    ap.add_argument("--fixture", help="offline registry mock JSON")
    ap.add_argument("--allowlist", default=os.path.join(HERE, "deps-allowlist.txt"))
    ap.add_argument("--only", action="append", help="restrict to a manifest path relative to root (repeatable)")
    ap.add_argument("--strict", action="store_true", help="WARN counts as a failure")
    ap.add_argument("--today", default=None)
    a = ap.parse_args(argv)
    now = dt.datetime.fromisoformat(a.today) if a.today else dt.datetime.utcnow()
    allow, errs = load_allowlist(a.allowlist, now.strftime("%Y-%m-%d"))
    reg = Registry(a.fixture)
    pp, pn = load_popular("popular-pypi.txt"), load_popular("popular-npm.txt")
    try:
        deps, findings, skipped = check(a.root, reg, now, allow, pp, pn, a.only)
    except ToolError as e:
        print(f"deps-exist: tool error: {e}", file=sys.stderr)
        return 2
    if skipped:
        print("note: typosquat check skipped (deps/popular-*.txt missing)")
    print(f"deps-exist: {len(deps)} dependencies checked")
    for e in errs:
        print(f"FAIL  allowlist: {e}")
    for lvl, chk, eco, name, msg in sorted(findings):
        print(f"{lvl:4}  [{chk}] {eco}:{name}: {msg}")
    fails = len(errs) + sum(1 for f in findings if f[0] == "FAIL")
    warns = sum(1 for f in findings if f[0] == "WARN")
    print(f"deps-exist: {fails} FAIL, {warns} WARN")
    return 1 if fails or (a.strict and warns) else 0


if __name__ == "__main__":
    sys.exit(main())
