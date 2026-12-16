"""MeshMapper observation-window regressions for issue #139."""
import asyncio
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import httpx
import pytest

import app


NOW = 1_700_000_000.0
DAY = 86400


@pytest.fixture
def coverage_window(monkeypatch, tmp_path):
  monkeypatch.setattr(app, "COVERAGE_API_URL", "https://meshmapper.net")
  monkeypatch.setattr(app, "COVERAGE_API_KEY", "test-region-key")
  monkeypatch.setattr(app, "COVERAGE_API_KEYS", ())
  monkeypatch.setattr(app, "COVERAGE_MAX_AGE_DAYS", 30.0)
  monkeypatch.setattr(app, "COVERAGE_CACHE_FILE", str(tmp_path / "cache.json"))
  monkeypatch.setattr(app, "coverage_cache", {
    "provider": None, "data": None, "fetched_at": 0.0,
    "cooldown_until": 0.0, "last_error": None, "source": None,
  })
  monkeypatch.setattr(app, "coverage_key_snapshots", {})
  monkeypatch.setattr(app, "coverage_key_cooldowns", {})
  monkeypatch.setattr(app, "coverage_legacy_data", [])
  monkeypatch.setattr(app.time, "time", lambda: NOW)
  return tmp_path / "cache.json"


def _square(grid_id, coverage_type, timestamp):
  # Field types and bounds follow the documented Coverage API response.
  return {
    "grid_id": grid_id,
    "bounds": {
      "south": 45.4032, "west": -75.7177,
      "north": 45.4059, "east": -75.7138,
    },
    "coverage_type": coverage_type,
    "timestamp": timestamp,
    "count": 1,
  }


def test_recent_weaker_ping_survives_before_grid_aggregation(
  monkeypatch, coverage_window,
):
  old_strong = _square("16816_-19718", "BIDIR", int(NOW - 60 * DAY))
  recent_weak = _square("16816_-19718", "DISC", int(NOW - DAY))
  old_only = _square("16817_-19718", "BIDIR", int(NOW - 60 * DAY))
  requests = []

  def upstream(request):
    requests.append(request)
    filtered = request.url.params.get("f_days") == "30"
    # The API aggregates only matching observations when f_days is present.
    # Without it, old BIDIR dominates recent DISC in the same square.
    squares = [recent_weak] if filtered else [old_strong, old_only]
    payload = {
      "success": True, "region": "TEST", "schema_version": 2,
      "generated_at": int(NOW), "grid_squares": copy.deepcopy(squares),
    }
    if filtered:
      payload["filters"] = {"days": 30}
    return httpx.Response(200, json=payload)

  real_client = httpx.AsyncClient
  monkeypatch.setattr(
    app.httpx, "AsyncClient",
    lambda **kwargs: real_client(
      transport=httpx.MockTransport(upstream), **kwargs),
  )

  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  response = TestClient(app.app).get("/coverage")

  assert response.status_code == 200
  assert response.json() == [recent_weak]
  assert requests[0].url.params["f_days"] == "30"
  saved = json.loads(coverage_window.read_text())
  assert saved["data"] == [recent_weak]


@pytest.mark.parametrize("new_age", [7.0, 0.0])
def test_window_change_rejects_cached_classification_until_resync(
  monkeypatch, coverage_window, new_age,
):
  strong = _square("16816_-19718", "BIDIR", int(NOW - 20 * DAY))
  weak = _square("16816_-19718", "DISC", int(NOW - DAY))
  old_only = _square("16817_-19718", "BIDIR", int(NOW - 60 * DAY))
  requests = []

  def upstream(request):
    requests.append(request)
    days = request.url.params.get("f_days")
    squares = {"30": [strong], "7": [weak], None: [strong, old_only]}[days]
    return httpx.Response(200, json={
      "success": True, "region": "TEST", "grid_squares": squares,
    })

  real_client = httpx.AsyncClient
  monkeypatch.setattr(
    app.httpx, "AsyncClient",
    lambda **kwargs: real_client(
      transport=httpx.MockTransport(upstream), **kwargs),
  )
  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  monkeypatch.setattr(app, "COVERAGE_MAX_AGE_DAYS", new_age)

  # A different window can change the dominant classification or reveal cells.
  # A visitor must not receive old-window data or trigger an upstream fetch.
  assert TestClient(app.app).get("/coverage").status_code == 503
  assert len(requests) == 1
  assert not app.coverage_key_snapshots

  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  response = TestClient(app.app).get("/coverage")
  assert response.status_code == 200
  expected = [weak] if new_age == 7.0 else [strong, old_only]
  assert response.json() == expected
  assert len(requests) == 2


@pytest.mark.parametrize("age_days", [0.5, 1.25])
def test_fractional_windows_use_exact_millisecond_cutoff(
  monkeypatch, coverage_window, age_days,
):
  monkeypatch.setattr(app, "COVERAGE_MAX_AGE_DAYS", age_days)
  url = app._coverage_request_url("https://meshmapper.net", "test-key")
  params = httpx.URL(url).params
  assert params.get("f_dstart") == str(int((NOW - age_days * DAY) * 1000))
  assert "f_days" not in params


@pytest.mark.parametrize("explicit_days", ["7", "90"])
def test_existing_date_and_radio_filters_are_not_broadened(
  coverage_window, explicit_days,
):
  older_start = int((NOW - 60 * DAY) * 1000)
  base = (
    "https://meshmapper.net/coverage.php?f_days=" + explicit_days
    + "&f_freq=910.525&include=repeaters&f_dstart=" + str(older_start)
  )
  params = httpx.URL(app._coverage_request_url(base, "test-key")).params
  assert params.get("f_dstart") == str(int((NOW - 30 * DAY) * 1000))
  assert params["f_days"] == explicit_days
  assert params["f_freq"] == "910.525"
  assert params["include"] == "repeaters"


@pytest.mark.parametrize("age_days", [float("nan"), float("inf")])
def test_invalid_age_cannot_silently_request_all_time(
  monkeypatch, coverage_window, age_days,
):
  monkeypatch.setattr(app, "COVERAGE_MAX_AGE_DAYS", age_days)
  with pytest.raises(app.HTTPException) as exc:
    app._coverage_request_url("https://meshmapper.net", "test-key")
  assert exc.value.status_code == 503
  assert exc.value.detail == "coverage_invalid_age_window"


def test_unsupported_scope_is_explicit_without_all_time_fallback(
  monkeypatch, coverage_window, capsys,
):
  secret = "test-region-key"
  # A pre-upgrade cache must neither be served nor hide the new scope error.
  coverage_window.write_text(json.dumps({
    "provider": "meshmapper", "fetched_at": NOW,
    "data": [_square("16816_-19718", "BIDIR", int(NOW - 60 * DAY))],
  }))
  requests = []

  def upstream(request):
    requests.append(request)
    return httpx.Response(400, json={
      "success": False, "error": "filters_not_supported",
      "message": "Do not echo credentials: " + secret,
    })

  real_client = httpx.AsyncClient
  monkeypatch.setattr(
    app.httpx, "AsyncClient",
    lambda **kwargs: real_client(
      transport=httpx.MockTransport(upstream), **kwargs),
  )
  assert asyncio.run(app._sync_meshmapper_coverage_once()) is False
  response = TestClient(app.app).get("/coverage")

  assert response.status_code == 503
  assert response.json()["detail"].startswith("coverage_filters_not_supported")
  assert app.coverage_cache["last_error"]["error"] == (
    "coverage_filters_not_supported"
  )
  assert len(requests) == 1
  assert requests[0].url.params["f_days"] == "30"
  assert secret not in response.text
  assert secret not in coverage_window.read_text()
  assert secret not in capsys.readouterr().out


def test_unsupported_key_does_not_hide_successful_filtered_keys(
  monkeypatch, coverage_window,
):
  monkeypatch.setattr(app, "COVERAGE_API_KEYS", ("region-key", "multi-key"))
  recent = _square("16816_-19718", "DISC", int(NOW - DAY))
  requests = []

  def upstream(request):
    requests.append(request)
    if request.url.params["key"] == "multi-key":
      return httpx.Response(400, json={
        "success": False, "error": "filters_not_supported",
      })
    return httpx.Response(200, json={
      "success": True, "region": "TEST", "grid_squares": [recent],
    })

  real_client = httpx.AsyncClient
  monkeypatch.setattr(
    app.httpx, "AsyncClient",
    lambda **kwargs: real_client(
      transport=httpx.MockTransport(upstream), **kwargs),
  )
  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  response = TestClient(app.app).get("/coverage")

  assert response.status_code == 200
  assert response.json() == [recent]
  assert response.headers.get("X-Coverage-Warning") == (
    "coverage_filters_not_supported"
  )
  error = app.coverage_cache["last_error"]
  assert error["error"] == "coverage_partial_failure"
  assert error["failed_keys"] == 1
  assert error["filter_errors"] == [
    {"key": 2, "error": "filters_not_supported"}
  ]
  assert len(requests) == 2
  assert all(request.url.params["f_days"] == "30" for request in requests)


def test_cached_classification_uses_last_successful_upstream_window(
  monkeypatch, coverage_window,
):
  strong = _square("16816_-19718", "BIDIR", int(NOW - 30 * DAY + 1))
  weak = _square("16816_-19718", "DISC", int(NOW - DAY))
  requests = []

  def upstream(request):
    requests.append(request)
    squares = [strong] if app.time.time() == NOW else [weak]
    return httpx.Response(200, json={
      "success": True, "region": "TEST", "grid_squares": squares,
    })

  real_client = httpx.AsyncClient
  monkeypatch.setattr(
    app.httpx, "AsyncClient",
    lambda **kwargs: real_client(
      transport=httpx.MockTransport(upstream), **kwargs),
  )
  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  monkeypatch.setattr(app.time, "time", lambda: NOW + 2)

  # Only upstream has the observations needed to choose the new dominant ping.
  # Serving a cached aggregate must not delete a cell based on that one ping.
  response = TestClient(app.app).get("/coverage")
  assert response.json() == [strong]
  assert len(requests) == 1

  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  assert TestClient(app.app).get("/coverage").json() == [weak]


@pytest.mark.parametrize("restarted_age", [30.0, 7.0, 0.0])
def test_persisted_window_is_checked_in_fresh_process(
  monkeypatch, coverage_window, restarted_age,
):
  recent = _square("16816_-19718", "DISC", int(NOW - DAY))
  app._update_coverage_cache("meshmapper", [recent], NOW)
  app._save_coverage_cache_file()
  script = (
    "import asyncio,json,app; app.time.time=lambda:1700000000.0; "
    "loaded=app._load_coverage_cache_file(); "
    "print(json.dumps({'loaded':loaded,'data':app.coverage_cache['data'],"
    "'origin':app.__file__}))"
  )
  env = {
    "PATH": os.environ["PATH"],
    "PYTHONPATH": str(Path(app.__file__).parent),
    "PYTHONDONTWRITEBYTECODE": "1", "GIT_CHECK_ENABLED": "false",
    "COVERAGE_API_URL": "https://meshmapper.net",
    "COVERAGE_API_KEY": "test-region-key",
    "COVERAGE_MAX_AGE_DAYS": str(restarted_age),
    "COVERAGE_CACHE_FILE": str(coverage_window),
  }
  result = subprocess.run(
    [sys.executable, "-c", script], env=env,
    cwd=Path(app.__file__).parent, capture_output=True, text=True, timeout=15,
  )
  assert result.returncode == 0, result.stderr
  restored = json.loads(result.stdout.strip().splitlines()[-1])
  assert restored["origin"] == app.__file__
  assert restored["loaded"] is (restarted_age == 30.0)
  assert restored["data"] == ([recent] if restarted_age == 30.0 else None)


def test_old_cache_rejects_data_without_resetting_key_quota(
  coverage_window,
):
  key_id = app._coverage_key_id("test-region-key")
  retry_at = NOW + 3600
  coverage_window.write_text(json.dumps({
    "provider": "meshmapper", "fetched_at": NOW,
    "data": [_square("16816_-19718", "BIDIR", int(NOW - 60 * DAY))],
    "key_snapshots": {key_id: [{"grid_id": "old-window"}]},
    "key_cooldowns": {key_id: retry_at},
  }))

  assert app._load_coverage_cache_file() is False
  assert app.coverage_cache["data"] is None
  assert not app.coverage_key_snapshots
  assert app.coverage_key_cooldowns == {key_id: retry_at}
  response = TestClient(app.app).get("/coverage")
  assert response.status_code == 429
  assert "retry_in_seconds=3600" in response.json()["detail"]


@pytest.mark.parametrize("setting,value", [
  ("COVERAGE_API_KEY", "replacement-key"),
  ("COVERAGE_API_KEYS", ("replacement-one", "replacement-two")),
  ("COVERAGE_API_URL", "https://meshmapper.net?f_freq=910.525"),
])
def test_changed_source_cannot_reuse_another_configuration_snapshot(
  monkeypatch, coverage_window, setting, value,
):
  recent = _square("16816_-19718", "DISC", int(NOW - DAY))
  app._update_coverage_cache("meshmapper", [recent], NOW)
  app._save_coverage_cache_file()
  monkeypatch.setattr(app, setting, value)

  response = TestClient(app.app).get("/coverage")
  assert response.status_code == 503
  assert app.coverage_cache["data"] is None
  assert not app.coverage_key_snapshots


@pytest.mark.parametrize("age_days", [0.0, -1.0])
def test_all_time_multi_region_scope_sends_no_date_filter(
  monkeypatch, coverage_window, age_days,
):
  monkeypatch.setattr(app, "COVERAGE_MAX_AGE_DAYS", age_days)
  old = _square("16816_-19718", "BIDIR", int(NOW - 60 * DAY))
  requests = []

  def upstream(request):
    requests.append(request)
    assert not any(name.startswith("f_") for name in request.url.params)
    return httpx.Response(200, json={
      "success": True, "region": "AAA,BBB", "grid_squares": [old],
    })

  real_client = httpx.AsyncClient
  monkeypatch.setattr(
    app.httpx, "AsyncClient",
    lambda **kwargs: real_client(
      transport=httpx.MockTransport(upstream), **kwargs),
  )
  assert asyncio.run(app._sync_meshmapper_coverage_once()) is True
  assert TestClient(app.app).get("/coverage").json() == [old]
  assert len(requests) == 1
