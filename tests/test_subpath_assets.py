"""Exercise the real ASGI mount, not just the URLs in the HTML."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


BACKEND = Path(__file__).resolve().parents[1] / "backend"


@pytest.mark.parametrize("base", ["", "/livemap", "/maps/region"])
def test_public_map_assets_and_routes(base):
  script = r'''
import os
from pathlib import Path

from fastapi.testclient import TestClient
import app

base = os.environ["APP_BASE_PATH"]
assert app.APP_BASE_PATH == base
client = TestClient(app.app, follow_redirects=False)
for prefix in dict.fromkeys((base, "")):
  page = client.get(prefix + "/")
  assert page.status_code == 200
  assert "meshmap_session" not in client.cookies
  assert "data-prod-token" not in page.text
  assert client.get(prefix or "/").status_code == 200
  for name, mime in [("styles.css", "css"), ("map-renderer.mjs", "javascript"),
                     ("app.js", "javascript"), ("turnstile.js", "javascript")]:
    path = "/static/" + name
    if name in ("styles.css", "map-renderer.mjs"):
      assert '"' + base + path + '?v=' in page.text
    asset = client.get(prefix + path + "?v=1")
    assert asset.status_code == 200, (asset.url, asset.status_code)
    assert mime in asset.headers["content-type"]
    assert asset.content == (Path("static") / name).read_bytes()
  icon = base + "/static/logo.png"
  assert f'href="{icon}"' in page.text
  assert f'property="og:image" content="http://testserver{icon}"' in page.text
  assert client.get(icon).status_code == 200
  assert client.get(prefix + "/static/missing.css").status_code == 404
  assert client.get(prefix + "/sw.js").status_code == 200
  assert client.get(prefix + "/snapshot").status_code == 200
  with client.websocket_connect(prefix + "/ws") as ws:
    assert ws.receive_json()["type"] == "snapshot"
if base:
  assert client.get(base + "-other/static/app.js").status_code == 404
'''
  env = {**os.environ, "APP_BASE_PATH": base, "PROD_MODE": "false",
         "TURNSTILE_ENABLED": "false", "SITE_ICON": "", "SITE_OG_IMAGE": ""}
  result = subprocess.run([sys.executable, "-c", script], cwd=BACKEND,
                          env=env, capture_output=True, text=True, timeout=20)
  assert result.returncode == 0, result.stdout + result.stderr
