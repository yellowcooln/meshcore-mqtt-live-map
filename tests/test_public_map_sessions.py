import secrets

import pytest
from fastapi.testclient import TestClient

import app


@pytest.fixture
def client(monkeypatch):
  monkeypatch.setattr(app, "PROD_MODE", True)
  monkeypatch.setattr(app, "PROD_TOKEN", secrets.token_hex(24))
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", False)
  return TestClient(app.app)


@pytest.mark.parametrize("path", ["/", "/map"])
def test_page(client, path):
  page = client.get(path)
  assert page.status_code == 200
  assert app.PROD_TOKEN not in page.text
  assert "data-prod-token" not in page.text
  for route in ("/api/nodes", "/snapshot", "/stats", "/peers/sample"):
    assert client.get(route).status_code == 200
  weather = "/weather/radar/country-bounds?lat=nan&lon=-71"
  assert client.get(weather).status_code == 400
  assert TestClient(app.app).get(weather).status_code == 401


ORIGIN = {"origin": "http://testserver"}


def test_renew(client, monkeypatch):
  path = "/session/renew"
  assert client.post(path, headers=ORIGIN).status_code == 401
  client.get("/")
  old = client.cookies["meshmap_session"]
  for headers in ({}, {"origin": "null"}, {"origin": "https://other"}):
    assert client.post(path, headers=headers).status_code == 403
  assert client.post(path, headers=ORIGIN).status_code == 204
  assert client.cookies["meshmap_session"] != old
  assert client.get("/snapshot").headers["cache-control"] == "no-store"
  for query in ("?token=", "?token=bad", "?access_token=bad"):
    assert client.get("/api/nodes" + query).status_code == 401
  assert client.get("/snapshot", headers={"x-token": "bad"}).status_code == 401
  client.cookies.clear()
  client.cookies.set("meshmap_session", old + "x")
  assert client.get("/snapshot").status_code == 401
  client.cookies.set("meshmap_session", old)
  monkeypatch.setattr(app.browser, "TTL", 0)
  assert client.get("/snapshot").status_code == 401
  assert client.post(path, headers=ORIGIN).status_code == 401


def test_ws(client, monkeypatch):
  client.get("/")
  for headers in ({}, {"origin": "null"}, {"origin": "https://other"}):
    with client.websocket_connect("/ws", headers=headers) as ws:
      assert ws.receive()["code"] == 1008
  with client.websocket_connect("/ws", headers=ORIGIN) as ws:
    assert ws.receive_json()["type"] == "snapshot"
    monkeypatch.setattr(app.browser, "TTL", 0)
    ws.send_text("ping")
    assert ws.receive()["code"] == 4001


def test_ingress(client):
  public = TestClient(app.app, base_url="http://map.example.org")
  page = public.get("/", headers={"x-forwarded-proto": "http"})
  assert "Secure" in page.headers["set-cookie"]
  value = public.cookies["meshmap_session"]
  client.cookies.set("meshmap_session", value)
  assert client.get("/snapshot").status_code == 401
  forged = {"x-forwarded-proto": "https", "origin": "https://testserver"}
  client.get("/")
  assert client.post("/session/renew", headers=forged).status_code == 403


def test_secure(client, monkeypatch):
  tls = TestClient(app.app, base_url="https://localhost")
  cookie = tls.get("/").headers["set-cookie"].lower()
  for attr in ("httponly", "secure", "samesite=lax", "max-age=900"):
    assert attr in cookie
  assert "secure" not in client.get("/").headers["set-cookie"].lower()
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", True)
  monkeypatch.setattr(app, "turnstile_verifier", None)
  assert 'id="map"' not in client.get("/").text
  assert client.get("/snapshot").status_code == 401
