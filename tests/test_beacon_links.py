"""Beacon navigation uses full-key lookup, never a guessed UUID or prefix."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import app


KEY = "ab" * 32
NODE_ID = "11111111-2222-4333-8444-555555555555"
HTTP_CLIENT = httpx.AsyncClient


@pytest.fixture
def beacon_site(monkeypatch):
  monkeypatch.setattr(app, "BEACON_URL", "https://beacon.example/", raising=False)
  monkeypatch.setattr(
    app, "BEACON_API_URL", "http://beacon-origin/api/v1", raising=False)
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", False)
  calls = []
  # Shape from Beacon 2.3.4's exact pubkey lookup, with anonymized identity.
  page = {
    "items": [{"id": NODE_ID, "publicKey": KEY, "name": "Test repeater",
               "lastSeen": 1796697202636}],
    "hasMore": False, "sort": "lastSeen", "order": "desc",
  }


  def respond(request):
    calls.append(request)
    return httpx.Response(200, json=page)

  def client(**kwargs):
    assert kwargs["follow_redirects"] is False
    assert kwargs["trust_env"] is False
    return HTTP_CLIENT(transport=httpx.MockTransport(respond), **kwargs)

  monkeypatch.setattr(httpx, "AsyncClient", client)
  return TestClient(app.app), calls, page


def test_beacon_node_link_resolves_full_key_and_redirects(beacon_site):
  client, calls, _page = beacon_site
  client.cookies.set("meshmap_auth", "do-not-forward")
  response = client.get(
    f"/beacon/node/{KEY.upper()}", follow_redirects=False,
    headers={"Authorization": "Bearer do-not-forward"},
  )
  assert response.status_code == 302
  assert response.headers["location"] == (
    f"https://beacon.example/?tab=Nodes&node={NODE_ID}")
  assert response.headers["cache-control"] == "no-store"
  assert len(calls) == 1
  assert str(calls[0].url) == (
    f"http://beacon-origin/api/v1/nodes?pubkey={KEY}&limit=1")
  assert "authorization" not in calls[0].headers
  assert "cookie" not in calls[0].headers


@pytest.mark.parametrize("path", ["/", "/map"])
def test_beacon_public_url_is_rendered_but_api_origin_is_private(
  beacon_site, path
):
  client, calls, _page = beacon_site
  response = client.get(path)
  assert response.status_code == 200
  assert 'data-beacon-url="https://beacon.example/"' in response.text
  assert "beacon-origin" not in response.text
  assert calls == [], "rendering the map must not query Beacon"


@pytest.mark.parametrize("key", ["ab", "g" * 64, "ab" * 31, "ab" * 33])
def test_invalid_keys_never_query_beacon(beacon_site, key):
  client, calls, _page = beacon_site
  response = client.get(f"/beacon/node/{key}", follow_redirects=False)
  assert response.status_code == 400
  assert calls == []


@pytest.mark.parametrize("url", [
  "", "{{BEACON_URL}}", "javascript:alert(1)", "//beacon.example",
  "https://user:password@beacon.example", "https://beacon.example/#old",
])
def test_disabled_or_invalid_beacon_never_queries_upstream(
  beacon_site, monkeypatch, url
):
  client, calls, _page = beacon_site
  monkeypatch.setattr(app, "BEACON_URL", url)
  assert client.get(f"/beacon/node/{KEY}").status_code == 503
  assert calls == []


@pytest.mark.parametrize("items,has_more,status", [
  ([], False, 404),
  ([{"id": NODE_ID, "publicKey": "ab"}], False, 502),
  ([{"id": NODE_ID, "publicKey": "cd" * 32}], False, 502),
  ([{"id": "https://wrong.example", "publicKey": KEY}], False, 502),
  ([{"id": NODE_ID, "publicKey": KEY}], True, 502),
  ([{"id": NODE_ID, "publicKey": KEY}] * 2, False, 502),
  (None, False, 502),
])
def test_missing_ambiguous_or_mismatched_node_is_not_redirected(
  beacon_site, items, has_more, status
):
  client, calls, page = beacon_site
  page.update(items=items, hasMore=has_more)
  response = client.get(f"/beacon/node/{KEY}", follow_redirects=False)
  assert response.status_code == status
  assert "location" not in response.headers
  assert len(calls) == 1


def test_beacon_node_link_preserves_public_path_and_region(beacon_site,
                                                         monkeypatch):
  client, calls, _page = beacon_site
  monkeypatch.setattr(app, "BEACON_URL", (
    "https://beacon.example/radio/?iata=BOS&hash=old&view=observer"))
  response = client.get(f"/beacon/node/{KEY}", follow_redirects=False)
  assert response.headers["location"] == (
    f"https://beacon.example/radio/?iata=BOS&tab=Nodes&node={NODE_ID}")
  assert calls[0].url.host == "beacon-origin"


def test_default_api_base_uses_public_path_without_browser_query(
  beacon_site, monkeypatch
):
  client, calls, _page = beacon_site
  monkeypatch.setattr(app, "BEACON_URL", "https://beacon.example/radio/?iata=BOS")
  monkeypatch.setattr(app, "BEACON_API_URL", "")
  assert client.get(
    f"/beacon/node/{KEY}", follow_redirects=False).status_code == 302
  assert str(calls[0].url) == (
    f"https://beacon.example/radio/api/v1/nodes?pubkey={KEY}&limit=1")


@pytest.mark.parametrize("status,body", [
  (403, b"private upstream failure"),
  (302, b"redirect elsewhere"),
  (200, b"<html>Anubis challenge</html>"),
  (200, b"x" * (64 * 1024 + 1)),
  (200, b"[]"),
])
def test_upstream_failure_is_bounded_and_does_not_leak_origin(
  beacon_site, monkeypatch, status, body
):
  client, _calls, _page = beacon_site

  def respond(request):
    return httpx.Response(
      status, content=body, headers={"location": "http://private-upstream"})

  monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: HTTP_CLIENT(
    transport=httpx.MockTransport(respond), **kwargs))
  response = client.get(f"/beacon/node/{KEY}", follow_redirects=False)
  assert response.status_code == 502
  assert "location" not in response.headers
  assert "private" not in response.text
  assert "beacon-origin" not in response.text


def test_lookup_timeout_releases_capacity(beacon_site, monkeypatch):
  import beacon
  client, _calls, _page = beacon_site
  monkeypatch.setattr(beacon, "_LOOKUP_TIMEOUT", 0.02)

  async def stalled(_request) -> httpx.Response:
    await asyncio.sleep(10)
    return httpx.Response(504)

  monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: HTTP_CLIENT(
    transport=httpx.MockTransport(stalled), **kwargs))
  for _attempt in range(5):
    response = client.get(f"/beacon/node/{KEY}", follow_redirects=False)
    assert response.status_code == 502
    assert response.json()["detail"] == "beacon_lookup_unavailable"


def test_lookup_admission_is_bounded(beacon_site, monkeypatch):
  import beacon
  _client, calls, page = beacon_site

  async def run():
    release = asyncio.Event()

    async def respond(request):
      calls.append(request)
      await release.wait()
      return httpx.Response(200, json=page)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: HTTP_CLIENT(
      transport=httpx.MockTransport(respond), **kwargs))
    tasks = [asyncio.create_task(beacon.resolve_node_url(
      KEY, app.BEACON_URL, app.BEACON_API_URL)) for _ in range(8)]
    for _ in range(100):
      if len(calls) == 4 and sum(task.done() for task in tasks) == 4:
        break
      await asyncio.sleep(0.001)
    assert len(calls) == 4
    release.set()
    outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    assert sum(isinstance(value, str) for value in outcomes) == 4
    failures = [value for value in outcomes if not isinstance(value, str)]
    assert len(failures) == 4
    for value in failures:
      assert isinstance(value, app.HTTPException)
      assert value.status_code == 503

  asyncio.run(run())


@pytest.mark.parametrize("base_path", ["", "/livemap"])
def test_real_session_and_subpath_dispatch(base_path, tmp_path):
  script = r'''
import httpx
from fastapi.testclient import TestClient
import app
from turnstile import TurnstileVerifier

assert app.APP_BASE_PATH == BASE
assert app.BEACON_URL == 'https://beacon.example'
assert app.BEACON_API_URL == 'http://beacon-origin/api/v1'
assert app.TURNSTILE_ENABLED is True
client_class = httpx.AsyncClient
calls = []
def respond(request):
  calls.append(request)
  return httpx.Response(200, json={'items': [{'id': NODE_ID,
    'publicKey': KEY}], 'hasMore': False})
httpx.AsyncClient = lambda **kwargs: client_class(
  transport=httpx.MockTransport(respond), **kwargs)
client = TestClient(app.app)
path = BASE + '/beacon/node/' + KEY
for token in [None, 'invalid', 'expired']:
  client.cookies.clear()
  if token: client.cookies.set('meshmap_auth', token)
  assert client.get(path, follow_redirects=False).status_code == 401
assert not calls
assert isinstance(app.turnstile_verifier, TurnstileVerifier)
token = app.turnstile_verifier.issue_auth_token()
client.cookies.set('meshmap_auth', token)
response = client.get(path, follow_redirects=False)
assert response.status_code == 302, response.text
assert response.headers['location'].endswith('node=' + NODE_ID)
assert len(calls) == 1
for suffix in ['/', '/map']:
  response = client.get(BASE + suffix)
  assert response.status_code == 200
  assert 'data-beacon-url="https://beacon.example"' in response.text
  assert 'beacon-origin' not in response.text
  assert '{{BEACON_URL}}' not in response.text
app.turnstile_verifier.issued_tokens[token].expires_at = 0
assert client.get(path, follow_redirects=False).status_code == 401
assert len(calls) == 1
assert app.mqtt_client is None
'''
  script = (
    f"BASE = {json.dumps(base_path)}\nKEY = {json.dumps(KEY)}\n"
    f"NODE_ID = {json.dumps(NODE_ID)}\n" + script
  )
  env = {key: value for key, value in os.environ.items()
         if key in ("PATH", "LANG", "LC_ALL", "LD_LIBRARY_PATH")}
  env.update({
    "APP_BASE_PATH": base_path, "PROD_MODE": "true",
    "TURNSTILE_ENABLED": "true", "TURNSTILE_SITE_KEY": "test-site",
    "TURNSTILE_SECRET_KEY": "test-secret", "TURNSTILE_BOT_BYPASS": "false",
    "BEACON_URL": "https://beacon.example",
    "BEACON_API_URL": "http://beacon-origin/api/v1",
    "STATE_DIR": str(tmp_path), "BACKUP_DIR": str(tmp_path / "backup"),
    "GIT_CHECK_ENABLED": "false", "MQTT_HOST": "127.0.0.1",
    "TMPDIR": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1",
  })
  result = subprocess.run(
    [sys.executable, "-c", script],
    cwd=Path(__file__).resolve().parents[1] / "backend", env=env,
    capture_output=True, text=True, timeout=30,
  )
  assert result.returncode == 0, result.stdout + result.stderr
