"""The scan gates must report findings, and must never report a failed scan as clean.

Run: python3 -I -m unittest discover -s tests/scripts/static -p 'test_scan_gates.py'
The planted-token cases need docker and git; the tool-failure cases replace docker with a stub.
SCAN_GATE_SRC points the tests at another copy of tests/scripts/static (mutation controls).
"""

import os
import secrets
import shutil
import string
import subprocess
import tempfile
import unittest
from pathlib import Path

SRC = Path(os.environ.get("SCAN_GATE_SRC") or Path(__file__).parent).resolve()
ROOT = SRC.parents[2]

STUB = """#!/usr/bin/env bash
# stand-in for docker: prints $STUB_OUT, exits $STUB_RC
for a in "$@"; do
  if [[ "$a" == *"mypy --version"* ]]; then exit 0; fi
  if [[ "$a" == *:/out && -n "${STUB_REPORT:-}" ]]; then printf '%s' "$STUB_REPORT" > "${a%:/out}/results_json.json"; fi
done
printf '%s' "${STUB_ERR:-}" >&2
printf '%s' "${STUB_OUT:-}"
exit "${STUB_RC:-0}"
"""


def token() -> str:
    """A token-shaped value made at run time, so that none is stored in the repository."""
    alphabet = string.ascii_letters + string.digits
    return "gh" + "p_" + "".join(secrets.choice(alphabet) for _ in range(36))


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
         "-c", "core.hooksPath=/dev/null", *args],
        cwd=cwd, check=True, capture_output=True,
    )


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="scan-gate-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def run_script(self, script: Path, **env: str) -> subprocess.CompletedProcess[str]:
        clean = {k: v for k, v in os.environ.items() if k not in ("GITHUB_STEP_SUMMARY", "FAIL_ON")}
        return subprocess.run(
            ["bash", str(script)], capture_output=True, text=True, timeout=600,
            env={**clean, "STATIC_OUT": str(self.tmp / "out"), **env},
        )

    def stubbed(self, script: Path, out: str = "", rc: int = 0, **env: str) -> subprocess.CompletedProcess[str]:
        stub = self.tmp / "bin" / "docker"
        stub.parent.mkdir(exist_ok=True)
        stub.write_text(STUB)
        stub.chmod(0o755)
        return self.run_script(script, PATH=f"{stub.parent}:{os.environ['PATH']}", STUB_OUT=out, STUB_RC=str(rc), **env)

    def repo(self, planted: str = "") -> Path:
        repo = self.tmp / "repo"
        static = repo / "tests" / "scripts" / "static"
        static.mkdir(parents=True)
        for name in ("gitleaks.sh", "lib.sh", "summarize.py"):
            shutil.copy2(SRC / name, static / name)
        shutil.copy2(ROOT / ".gitleaks.toml", repo)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "base")
        if planted:
            (repo / "config.ini").write_text(f"github_token = {planted}\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "add")
            git(repo, "rm", "-q", "config.ini")  # removed again: only the history still holds it
            git(repo, "commit", "-qm", "remove")
        return repo


@unittest.skipUnless(shutil.which("docker"), "docker is required")
class PlantedToken(Base):
    def check(self, repo: Path, planted: str) -> None:
        r = self.run_script(repo / "tests/scripts/static/gitleaks.sh")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("config.ini", r.stdout)
        self.assertNotIn(planted, r.stdout + r.stderr)
        for f in (self.tmp / "out").iterdir():
            self.assertNotIn(planted, f.read_text(errors="replace"), f.name)

    def test_found_in_a_normal_clone(self) -> None:
        planted = token()
        self.check(self.repo(planted), planted)

    def test_found_in_a_linked_worktree(self) -> None:
        planted = token()
        repo = self.repo(planted)
        git(repo, "worktree", "add", "-q", "--detach", str(self.tmp / "linked"))
        self.check(self.tmp / "linked", planted)

    def test_a_repository_without_a_secret_is_clean(self) -> None:
        r = self.run_script(self.repo() / "tests/scripts/static/gitleaks.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class SecretScanToolFailure(Base):
    def test_failed_empty_or_unreadable_runs_are_tool_errors(self) -> None:
        script = self.repo() / "tests/scripts/static/gitleaks.sh"
        ok = "INF 3 commits scanned.\n"
        cases = {
            "scanner failed": dict(rc=1),
            "docker failed": dict(rc=125),
            "nothing at all": dict(rc=0),
            "no report": dict(rc=0, STUB_ERR=ok),
            "not a report": dict(out='{"error": "x"}', STUB_ERR=ok),
            "truncated report": dict(out="[{", STUB_ERR=ok),
            "no commits": dict(out="[]", STUB_ERR="INF 0 commits scanned.\n"),
            "logged error": dict(out="[]", STUB_ERR=ok + "1:00AM ERR git failed\n"),
            "findings code, empty report": dict(out="[]", rc=10, STUB_ERR=ok),
        }
        for name, case in cases.items():
            with self.subTest(name):
                self.assertEqual(self.stubbed(script, **case).returncode, 2)

    def test_a_shallow_clone_is_a_tool_error(self) -> None:
        repo = self.repo(token())
        git(self.tmp, "clone", "-q", "--depth", "1", f"file://{repo}", "shallow")
        r = self.stubbed(self.tmp / "shallow/tests/scripts/static/gitleaks.sh", out="[]", STUB_ERR="1 commits scanned")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_no_repository_is_a_tool_error(self) -> None:
        repo = self.repo()
        shutil.rmtree(repo / ".git")
        r = self.stubbed(repo / "tests/scripts/static/gitleaks.sh", out="[]", STUB_ERR="1 commits scanned",
                         GIT_CEILING_DIRECTORIES=str(self.tmp))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class SiblingToolFailure(Base):
    """A scanner that fails, or answers with something that is not a report, exits 2."""

    def test_tool_failures_are_not_clean_and_not_findings(self) -> None:
        error = '{"error": {"code": "ENOTFOUND", "summary": "request failed"}}'
        empty_checkov = '{"passed": 0, "failed": 0, "skipped": 0, "parsing_errors": 0}'
        cases: dict[str, list[dict]] = {
            "hadolint": [dict(rc=125), dict(rc=1, out="[]"), dict(rc=0, out="")],
            "bandit": [dict(rc=2, out='{"results": []}'), dict(out=error),
                       dict(out='{"results": [], "errors": [{"filename": "a.py"}], "metrics": {"_totals": {"loc": 9}}}')],
            "semgrep": [dict(rc=7, out='{"results": [], "errors": [], "paths": {"scanned": ["a"]}}'), dict(out=error),
                        dict(out='{"results": [], "errors": [], "paths": {"scanned": []}}'),
                        dict(out='{"results": [], "errors": [{"level": "error"}], "paths": {"scanned": ["a"]}}')],
            "ruff": [dict(rc=2, out="[]"), dict(rc=1, out="[]"), dict(out=error)],
            "mypy": [dict(rc=2), dict(rc=90), dict(rc=1)],
            "npm-audit": [dict(out=error), dict(rc=1, out=error), dict(rc=125)],
            "pip-audit": [dict(out=error), dict(out='{"dependencies": []}'), dict(rc=2, out='{"dependencies": [{}]}'),
                          dict(out='{"dependencies": [{"name": "x", "skip_reason": "y"}]}')],
            "osv-scanner": [dict(rc=127, out='{"results": []}'), dict(out=error), dict(rc=125)],
            "eslint": [dict(rc=2), dict(out="[]"), dict(rc=1, out='[{"filePath": "a", "messages": []}]')],
            "checkov": [dict(rc=2), dict(STUB_REPORT=empty_checkov), dict(STUB_REPORT="{")],
            "trivy-config": [dict(rc=1), dict(out=error), dict(out='{"SchemaVersion": 2}')],
            "trivy-images": [dict(rc=1), dict(rc=125), dict(out=""), dict(out=error)],  # the build, then the scan
        }
        for tool, runs in cases.items():
            for case in runs:
                with self.subTest(tool, **case):
                    r = self.stubbed(SRC / f"{tool}.sh", **case)
                    self.assertEqual(r.returncode, 2, r.stdout[-600:] + r.stderr[-600:])


if __name__ == "__main__":
    unittest.main()
