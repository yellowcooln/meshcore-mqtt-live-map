"""Release builds must refresh security fixes in existing dependencies."""

from pathlib import Path
import shlex

from packaging.requirements import Requirement
from packaging.version import Version
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]


def _runtime_commands():
  dockerfile = (ROOT / "backend/Dockerfile").read_text()
  runtime = dockerfile.rsplit("\nFROM ", 1)[-1]
  return [line[4:].strip() for line in
          runtime.replace("\\\n", " ").splitlines()
          if line.startswith("RUN ")]


def test_runtime_upgrades_existing_debian_packages_before_install():
  refresh = next(command for command in _runtime_commands()
                 if "apt-get update" in command)
  assert "apt-get upgrade -y" in refresh, (
      "Refresh existing base packages, not only named new dependencies")
  assert (refresh.index("apt-get update")
          < refresh.index("apt-get upgrade -y")
          < refresh.index("apt-get install"))


def test_runtime_installs_tracked_pip_tooling_before_app_requirements():
  manifest = ROOT / "backend/requirements-build.txt"
  assert manifest.is_file(), "Track pip tooling in a requirements manifest"
  lines = [line.strip() for line in manifest.read_text().splitlines()
           if line.strip() and not line.lstrip().startswith("#")]
  assert len(lines) == 1
  requirement = Requirement(lines[0])
  assert requirement.name == "pip"
  specifier, = requirement.specifier
  assert specifier.operator == "=="
  version = Version(specifier.version)
  assert not version.is_prerelease
  assert version >= Version("26.3")

  dockerfile = (ROOT / "backend/Dockerfile").read_text()
  assert any(line.startswith("COPY ") and "requirements-build.txt" in line
             for line in dockerfile.splitlines())
  install = next(command for command in _runtime_commands()
                 if "-r requirements-build.txt" in command)
  assert "python -m pip install" in install
  assert (install.index("-r requirements-build.txt")
          < install.index("-r requirements.txt"))


@pytest.mark.parametrize("option", ["pull", "no-cache"])
def test_publisher_refreshes_base_and_dependency_layers(option):
  workflow = yaml.safe_load(
      (ROOT / ".github/workflows/docker-publish.yml").read_text())
  build = next(step for step in workflow["jobs"]["docker"]["steps"]
               if step.get("uses", "").startswith(
                   "docker/build-push-action@"))
  assert build["with"].get(option) is True, (
      f"Published security updates require explicit {option}")


@pytest.mark.parametrize("option", ["--pull", "--no-cache"])
def test_ci_exercises_the_same_fresh_build_policy(option):
  workflow = yaml.safe_load(
      (ROOT / ".github/workflows/tests.yml").read_text())
  build = next(step for step in workflow["jobs"]["pytest"]["steps"]
               if "docker build " in step.get("run", ""))
  assert option in shlex.split(build["run"]), (
      f"CI must exercise refreshed image dependencies with {option}")


def test_node_assets_keep_reviewed_stable_lts_line():
  dockerfile = (ROOT / "backend/Dockerfile").read_text()
  stage = next(line for line in dockerfile.splitlines()
               if line.startswith("FROM node:"))
  version_text, variant = stage.split()[1].split(":", 1)[1].split("-", 1)
  version = Version(version_text)
  assert variant == "trixie-slim"
  assert version.major == 24
  assert not version.is_prerelease
  assert version >= Version("24.23.0")
