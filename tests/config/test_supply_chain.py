"""Supply-chain settings: every image is pinned by digest, update pull requests cover every manifest, the signing
workflow stays unable to run without a registry, and the security policy points to private reporting."""
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(os.environ.get("REPO_ROOT", Path(__file__).resolve().parents[2]))
SKIP = {"node_modules", ".git", "internal", ".venv", "dist"}
DIGEST = re.compile(r"\S+@sha256:[0-9a-f]{64}")


def files(*patterns):
    found = {p for pattern in patterns for p in ROOT.rglob(pattern)}
    return sorted(p for p in found if not SKIP & set(p.relative_to(ROOT).parts))


def rel_dir(path):
    return "/" + path.parent.relative_to(ROOT).as_posix().removeprefix(".")


@pytest.mark.parametrize("dockerfile", files("Dockerfile"), ids=lambda p: str(p.relative_to(ROOT)))
def test_base_images_are_pinned_by_digest(dockerfile):
    stages, external = set(), []
    for image, alias in re.findall(r"^FROM (\S+)(?: AS (\S+))?", dockerfile.read_text(), re.M):
        if image not in stages:
            external.append(image)
        stages.add(alias)
    assert external and [i for i in external if not DIGEST.fullmatch(i)] == []


class ComposeLoader(yaml.SafeLoader):
    """Accepts Compose's !override and !reset tags."""


ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def test_compose_images_are_pinned_by_digest():
    images = [s["image"] for f in files("docker-compose*.yml")
              for s in yaml.load(f.read_text(), Loader=ComposeLoader)["services"].values()
              if "image" in s]
    assert images and [i for i in images if not DIGEST.fullmatch(i)] == []


def test_scanner_python_image_is_the_api_base():
    base = re.search(r"^FROM (python\S+)", (ROOT / "api/Dockerfile").read_text(), re.M).group(1)
    assert f'PY_IMG="{base}"' in (ROOT / "tests/scripts/static/lib.sh").read_text()


def test_dependabot_covers_every_manifest():
    config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
    covered = {(u["package-ecosystem"], d) for u in config["updates"] for d in u.get("directories", [u.get("directory")])}
    needed = {("docker", rel_dir(p)) for p in files("Dockerfile")}
    needed |= {("pip", rel_dir(p)) for p in files("requirements*.txt") if "==" in p.read_text()}
    needed |= {("npm", rel_dir(p)) for p in files("package-lock.json")}
    needed |= {("docker-compose", "/"), ("github-actions", "/")}
    needed = {(e, d.rstrip("/") or "/") for e, d in needed}
    assert needed - covered == set()


WORKFLOW = ROOT / ".github/workflows/release-sign.yml"


def workflow():
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)


def test_signing_workflow_starts_by_hand_only():
    assert set(workflow()["on"]) == {"workflow_dispatch"}


def test_signing_workflow_pins_actions_and_limits_token():
    flow = workflow()
    uses = [s["uses"] for j in flow["jobs"].values() for s in j["steps"] if "uses" in s]
    assert uses and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u) for u in uses), uses
    assert flow["permissions"] == {"contents": "read"}
    assert "permissions" not in flow["jobs"]["registry"]


@pytest.mark.parametrize(("registry", "code"), [("", 1), ("registry.example.org/x", 0)])
def test_signing_workflow_stops_without_a_registry(registry, code):
    flow = workflow()
    script = flow["jobs"]["registry"]["steps"][0]["run"]
    env = {"PATH": os.environ["PATH"], "IMAGE_REGISTRY": registry}
    assert subprocess.run(["bash", "-eo", "pipefail", "-c", script], env=env, capture_output=True).returncode == code
    image = flow["jobs"]["image"]
    assert image["needs"] == "registry" and "vars.IMAGE_REGISTRY != ''" in image["if"]


def test_security_policy_uses_private_reporting():
    text = (ROOT / "SECURITY.md").read_text()
    assert "private vulnerability reporting" in text
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+", text), "no email address"
