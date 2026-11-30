"""Keep the managed heatmap's classic browser build and license together."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
HEAT_ASSET = "vendor/leaflet-heat/leaflet-heat-global.js"


def test_heatmap_dependency_is_explicitly_managed():
  package = json.loads((ROOT / "backend/package.json").read_text())
  lock = json.loads((ROOT / "backend/package-lock.json").read_text())
  assert package["dependencies"].get("leaflet.heat") == "1.0.1"
  assert lock["packages"][""]["dependencies"]["leaflet.heat"] == "1.0.1"
  assert lock["packages"]["node_modules/leaflet.heat"]["version"] == "1.0.1"


def test_page_loads_same_origin_classic_heatmap_before_app():
  html = (ROOT / "backend/static/index.html").read_text()
  expected = "{{STATIC_BASE}}/" + HEAT_ASSET
  assert f'<script src="{expected}?v={{{{ASSET_VERSION}}}}"' in html
  assert "unpkg.com/leaflet.heat@" not in html
  assert html.index(expected) < html.index("/map-renderer.mjs")


def test_vendor_builder_copies_global_heatmap_and_license(tmp_path):
  backend = tmp_path / "backend"
  scripts = backend / "scripts"
  scripts.mkdir(parents=True)
  shutil.copyfile(ROOT / "backend/scripts/vendor-assets.mjs",
                  scripts / "vendor-assets.mjs")
  # Only filesystem/package inputs are fixtures; execute the real builder.
  files = {
    "maplibre-gl/dist/maplibre-gl.mjs": "renderer entry",
    "maplibre-gl/dist/maplibre-gl-shared.mjs": "renderer shared",
    "maplibre-gl/dist/maplibre-gl-worker.mjs": "renderer worker",
    "maplibre-gl/dist/maplibre-gl.css": "renderer css",
    "maplibre-gl/LICENSE.txt": "renderer license",
    "@maplibre/maplibre-gl-leaflet/leaflet-maplibre-gl.js": "bridge",
    "@maplibre/maplibre-gl-leaflet/LICENSE": "bridge license",
    "leaflet.heat/dist/leaflet-heat-global.js": "classic heatmap build",
    "leaflet.heat/dist/leaflet-heat.js": "wrong ESM build",
    "leaflet.heat/LICENSE": "heatmap license",
  }
  for name, text in files.items():
    path = backend / "node_modules" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
  result = subprocess.run(["node", str(scripts / "vendor-assets.mjs")],
                          capture_output=True, text=True, timeout=10)
  assert result.returncode == 0, result.stderr
  assert (backend / "static" / HEAT_ASSET).is_file()
  assert (backend / "static" / HEAT_ASSET).read_text() == (
    "classic heatmap build"
  )
  assert (backend / "static/vendor/leaflet-heat/LICENSE").read_text() == (
    "heatmap license"
  )
  assert not (backend / "static/vendor/leaflet-heat/leaflet-heat.js").exists()


def test_renderer_css_integrity_matches_installed_package():
  modules = Path(os.environ.get("MESHCORE_TEST_NODE_MODULES",
                                ROOT / "backend/node_modules"))
  css = modules / "maplibre-gl/dist/maplibre-gl.css"
  assert css.is_file(), "npm ci is required for renderer verification"
  html = (ROOT / "backend/static/index.html").read_text()
  match = re.search(
    r'maplibre-gl\.css"\s+integrity="([^"]+)"', html
  )
  assert match, "renderer stylesheet must retain its integrity check"
  expected = "sha384-" + base64.b64encode(
    hashlib.sha384(css.read_bytes()).digest()
  ).decode()
  assert match.group(1) == expected


@pytest.mark.parametrize("base_path", ["", "/socal"])
def test_rendered_heatmap_url_respects_public_base_path(base_path):
  script = """
import app
from fastapi.testclient import TestClient
import os
assert app.APP_BASE_PATH == os.environ['APP_BASE_PATH']
response = TestClient(app.app).get('/')
assert response.status_code == 200
expected = app.APP_BASE_PATH + '/static/' + HEAT_ASSET
assert expected + '?v=' in response.text
assert '{{STATIC_BASE}}' not in response.text
""".replace("HEAT_ASSET", repr(HEAT_ASSET))
  env = {**os.environ, "APP_BASE_PATH": base_path,
         "TURNSTILE_ENABLED": "false", "PROD_MODE": "false"}
  result = subprocess.run([sys.executable, "-c", script],
                          cwd=ROOT / "backend", env=env,
                          capture_output=True, text=True, timeout=15)
  assert result.returncode == 0, result.stdout + result.stderr
