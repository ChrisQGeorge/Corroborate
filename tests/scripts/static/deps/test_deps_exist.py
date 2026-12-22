"""Offline unit tests for deps_exist.py (registry mocked). Run: python3 -I -m unittest discover -s tests/scripts/static/deps -p 'test_*.py'"""
import contextlib, io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import deps_exist as D

NOW = "2026-12-21"
OLD = {"info": {"project_urls": {"Source": "https://github.com/x/y"}}, "releases": {f"1.{i}": [{"upload_time_iso_8601": "2020-01-0%dT00:00:00Z" % (i + 1)}] for i in range(5)}}
NEWPKG = {"info": {"project_urls": {}}, "releases": {"0.1": [{"upload_time_iso_8601": "2026-12-15T00:00:00Z"}]}}


def run(files, fixture, allow=None, extra=()):
    with tempfile.TemporaryDirectory() as t:
        for rel, body in files.items():
            p = os.path.join(t, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(body)
        fx = os.path.join(t, "fx.json"); json.dump(fixture, open(fx, "w"))
        al = os.path.join(t, "allow.txt"); open(al, "w").write(allow or "")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = D.main(["--root", t, "--fixture", fx, "--allowlist", al, "--today", NOW, *extra])
        return rc, out.getvalue()


class T(unittest.TestCase):
    def test_hallucinated_name_hard_fails(self):
        rc, out = run({"api/requirements.txt": "fastapi==1.0\nfastapi-turbo-auth-helper==0.3.1\n"}, {"pypi": {"fastapi": OLD}})
        self.assertEqual(rc, 1); self.assertIn("fastapi-turbo-auth-helper", out); self.assertIn("404", out)

    def test_clean(self):
        rc, out = run({"api/requirements.txt": "fastapi==1.0\n"}, {"pypi": {"fastapi": OLD}})
        self.assertEqual(rc, 0, out)

    def test_new_single_norepo_warn_not_fail(self):
        rc, out = run({"api/requirements.txt": "shinything==0.1\n"}, {"pypi": {"shinything": NEWPKG}})
        self.assertEqual(rc, 0)
        for c in ("[new]", "[single-release]", "[no-repo]"): self.assertIn(c, out)
        rc, _ = run({"api/requirements.txt": "shinything==0.1\n"}, {"pypi": {"shinything": NEWPKG}}, extra=["--strict"])
        self.assertEqual(rc, 1)

    def test_unpinned_url_and_in_file(self):
        rc, out = run({"api/requirements.txt": "fastapi>=1\ngit+https://example.com/x.git\n", "api/requirements.in": "fastapi\n"}, {"pypi": {"fastapi": OLD}})
        self.assertEqual(rc, 1); self.assertIn("[unpinned]", out); self.assertIn("[url]", out)
        self.assertEqual(out.count("[unpinned]"), 1)

    def test_typosquat(self):
        rc, out = run({"api/requirements.txt": "reqeusts==2.0.0\n"}, {"pypi": {"reqeusts": OLD}})
        self.assertIn("[typosquat]", out); self.assertIn("'requests'", out)

    def test_npm_404_and_lock(self):
        pk = json.dumps({"dependencies": {"left-padz": "^1.0.0"}})
        lock = json.dumps({"packages": {"": {}, "node_modules/left-padz": {"version": "1.0.0", "resolved": "https://registry.npmjs.org/left-padz/-/x.tgz"}}})
        rc, out = run({"web/package.json": pk, "web/package-lock.json": lock}, {"npm": {}})
        self.assertEqual(rc, 1); self.assertIn("npm:left-padz", out)

    def test_allowlist_needs_reason_and_expiry(self):
        f = {"api/requirements.txt": "shinything==0.1\n"}; fx = {"pypi": {"shinything": NEWPKG}}
        ok = "".join(f"{c}:shinything  # reason: ours expires: 2027-01-01\n" for c in ("new", "single-release", "no-repo"))
        rc, out = run(f, fx, allow=ok, extra=["--strict"]); self.assertEqual(rc, 0, out)
        rc, out = run(f, fx, allow="new:shinything\n"); self.assertEqual(rc, 1); self.assertIn("allowlist", out)
        rc, out = run(f, fx, allow="new:shinything  # reason: x expires: 2026-01-01\n"); self.assertEqual(rc, 1); self.assertIn("EXPIRED", out)

    def test_allowlist_cannot_silence_404(self):
        rc, out = run({"api/requirements.txt": "ghostpkg==1\n"}, {"pypi": {}}, allow="*:ghostpkg  # reason: x expires: 2027-01-01\n")
        self.assertEqual(rc, 1); self.assertIn("ghostpkg", out)


if __name__ == "__main__":
    unittest.main()
