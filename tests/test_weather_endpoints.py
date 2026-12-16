import pytest
from fastapi.testclient import TestClient

import app
from country_codes import ISO_ALPHA3_BY_ALPHA2
import weather


class _DummyResponse:
  def __init__(self, payload, status_code=200):
    self._payload = payload
    self.status_code = status_code

  def raise_for_status(self):
    if self.status_code >= 400:
      request = app.httpx.Request("GET", "https://example.test")
      response = app.httpx.Response(self.status_code, request=request)
      raise app.httpx.HTTPStatusError(
        f"HTTP {self.status_code}",
        request=request,
        response=response,
      )

  def json(self):
    return self._payload


class _DummyAsyncClient:
  def __init__(self, calls, responses):
    self.calls = calls
    self.responses = responses

  async def __aenter__(self):
    return self

  async def __aexit__(self, exc_type, exc, tb):
    return False

  async def get(self, url, params=None):
    self.calls.append((url, params))
    response = self.responses.get(url)
    if response is None:
      raise RuntimeError(f"unexpected_url: {url}")
    return response


def test_weather_country_bounds_rejects_invalid_coords(monkeypatch):
  monkeypatch.setattr(app, "PROD_MODE", False)
  client = TestClient(app.app)

  response = client.get(
    "/weather/radar/country-bounds",
    params={"lat": "nan", "lon": "-71.0"},
  )

  assert response.status_code == 400
  assert response.json().get("detail") == "invalid_coords"


def test_weather_country_bounds_requires_prod_token(monkeypatch):
  monkeypatch.setattr(app, "PROD_MODE", True)
  monkeypatch.setattr(app, "PROD_TOKEN", "secret-token")
  client = TestClient(app.app)

  response = client.get(
    "/weather/radar/country-bounds",
    params={"lat": "42.36", "lon": "-71.05"},
  )

  assert response.status_code == 401
  assert response.json().get("detail") == "unauthorized"


def test_bundled_iso_country_codes():
  codes = ISO_ALPHA3_BY_ALPHA2
  assert len(codes) == len(set(codes.values())) == 249
  for two, three in codes.items():
    assert len(two) == 2 and len(three) == 3
    for s in (two, three):
      assert s.isascii() and s.isalpha() and s.isupper()
  for two, three in {
    "GB": "GBR", "DE": "DEU", "AU": "AUS", "CA": "CAN", "JP": "JPN",
    "ZA": "ZAF", "BR": "BRA", "PR": "PRI", "AX": "ALA", "AQ": "ATA",
  }.items():
    assert codes[two] == three


@pytest.mark.parametrize("code", ["US", " us "])
def test_weather_country_bounds_success_and_cache(monkeypatch, code):
  monkeypatch.setattr(app, "PROD_MODE", False)
  monkeypatch.setattr(weather, "_radar_country_bounds_cache", {})

  calls = []
  responses = {
    "https://api.bigdatacloud.net/data/reverse-geocode-client": _DummyResponse(
      {"countryCode": code, "countryName": "United States"}
    ),
    "https://www.geoboundaries.org/api/current/gbOpen/USA/ADM0/": _DummyResponse(
      {"simplifiedGeometryGeoJSON": "https://example.test/usa.geo.json"}
    ),
    "https://example.test/usa.geo.json": _DummyResponse(
      {
        "type": "FeatureCollection",
        "features": [
          {
            "type": "Feature",
            "geometry": {
              "type": "Polygon",
              "coordinates": [[
                [-72.2, 41.8],
                [-70.0, 41.8],
                [-70.0, 43.0],
                [-72.2, 43.0],
                [-72.2, 41.8],
              ]],
            },
          }
        ],
      }
    ),
  }

  def fake_async_client(*_args, **_kwargs):
    return _DummyAsyncClient(calls=calls, responses=responses)

  monkeypatch.setattr(weather.httpx, "AsyncClient", fake_async_client)
  client = TestClient(app.app)

  first = client.get(
    "/weather/radar/country-bounds",
    params={"lat": "42.3601", "lon": "-71.0589"},
  )
  second = client.get(
    "/weather/radar/country-bounds",
    params={"lat": "42.3601", "lon": "-71.0589"},
  )

  assert first.status_code == 200, first.json()
  assert second.status_code == 200
  payload = first.json()
  assert payload["country_code"] == "US"
  assert payload["country_iso3"] == "USA"
  assert payload["source"] == "bigdatacloud+geoboundaries"
  assert payload["boundingbox"] == [41.8, 43.0, -72.2, -70.0]
  assert payload["bounds"] == {
    "south": 41.8, "north": 43.0, "west": -72.2, "east": -70.0
  }
  assert payload == second.json()

  reverse = "https://api.bigdatacloud.net/data/reverse-geocode-client"
  assert [url for url, _params in calls] == [
    reverse,
    "https://www.geoboundaries.org/api/current/gbOpen/USA/ADM0/",
    "https://example.test/usa.geo.json",
    reverse,
  ]


@pytest.mark.parametrize(
  "country_code, status, detail",
  [
    (None, 404, "country_not_found"),
    (" ", 404, "country_not_found"),
    ("ZZ", 502, "country_iso_lookup_failed"),
    ("USA", 502, "country_iso_lookup_failed"),
    ("u\u017f", 502, "country_iso_lookup_failed"),
  ],
)
def test_unmapped_country_stops_before_boundaries(
  monkeypatch, country_code, status, detail
):
  monkeypatch.setattr(app, "PROD_MODE", False)
  monkeypatch.setattr(weather, "_radar_country_bounds_cache", {})
  reverse = "https://api.bigdatacloud.net/data/reverse-geocode-client"
  calls = []
  responses = {reverse: _DummyResponse({"countryCode": country_code})}
  monkeypatch.setattr(
    weather.httpx, "AsyncClient",
    lambda **kwargs: _DummyAsyncClient(calls, responses),
  )
  response = TestClient(app.app).get(
    "/weather/radar/country-bounds", params={"lat": 42.25, "lon": -71.2}
  )
  assert response.status_code == status
  assert response.json() == {"detail": detail}
  assert [url for url, _ in calls] == [reverse]
  assert not weather._radar_country_bounds_cache
