"""Check link cards without a browser, broker or tile service."""
from html.parser import HTMLParser
from io import BytesIO
import time
from urllib.parse import unquote

from fastapi.testclient import TestClient
from PIL import Image
import pytest

import app
from state import DeviceState


KEY = "AB12" * 16
NAME = 'Hill & Ridge "A"'


class Card(HTMLParser):
  def __init__(self, text):
    super().__init__()
    self.tags = {}
    self.feed(text)

  def handle_starttag(self, tag, attrs):
    if tag == "meta":
      fields = dict(attrs)
      key = fields.get("name") or fields.get("property")
      if key and key.startswith(("og:", "twitter:")):
        assert key not in self.tags
        self.tags[key] = fields["content"]


@pytest.fixture
def client(monkeypatch):
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", False)
  monkeypatch.setattr(app, "SITE_TITLE", "Test Mesh")
  monkeypatch.setattr(app, "SITE_OG_IMAGE", "https://cdn.example/icon.png")
  monkeypatch.setattr(app, "PROD_TOKEN", "test-secret")
  monkeypatch.setattr(app, "_within_map_radius", lambda lat, lon: lat > 0)
  target = DeviceState(KEY, 42.25, -71.2, time.time(), name=NAME)
  monkeypatch.setattr(app, "devices", {KEY: target})
  return TestClient(app.app, base_url="https://map.example")


@pytest.mark.parametrize("path", ["/", "/map", "/?node=" + "0" * 64])
def test_site_icon_is_default_share_image(client, monkeypatch, path):
  icon = "https://cdn.example/mesh.png?size=256&v=2"
  monkeypatch.setattr(app, "SITE_ICON", icon)
  monkeypatch.setattr(app, "SITE_OG_IMAGE", "")
  page = client.get(path)
  tags = Card(page.text).tags
  assert tags.get("og:image") == icon
  assert tags["twitter:image"] == tags["og:image:secure_url"] == icon
  assert tags["twitter:card"] == "summary"
  assert "og:image:width" not in tags and "og:image:height" not in tags
  assert 'href="https://cdn.example/mesh.png?size=256&amp;v=2"' in page.text
  icons = client.get("/manifest.webmanifest").json()["icons"]
  assert {i["src"] for i in icons} == {icon}


def test_default_logo_is_served_without_operator_mount(client, monkeypatch):
  monkeypatch.setattr(app, "SITE_ICON", "/static/logo.png")
  monkeypatch.setattr(app, "SITE_OG_IMAGE", "")
  tags = Card(client.get("/").text).tags
  assert tags["og:image"] == "https://map.example/static/logo.png"
  logo = client.get(tags["og:image"])
  assert logo.status_code == 200
  assert logo.headers["content-type"] == "image/png"
  with Image.open(BytesIO(logo.content)) as image:
    image.verify()
  assert client.head(tags["og:image"]).status_code == 200
  assert client.get("/static/missing.png").status_code == 404


def test_local_logo_override_takes_precedence(tmp_path):
  (tmp_path / "default-logo.png").write_bytes(b"packaged")
  client = TestClient(app._MapStaticFiles(directory=str(tmp_path)))
  assert client.get("/logo.png").content == b"packaged"
  (tmp_path / "logo.png").write_bytes(b"custom")
  assert client.get("/logo.png").content == b"custom"


@pytest.mark.parametrize("banner, expected, card", [
  (" ", "static/brand.png?x=1&v=2", "summary"),
  ("/static/banner.jpg", "static/banner.jpg", "summary_large_image"),
])
def test_subpath_share_branding(client, monkeypatch, banner, expected, card):
  import config

  monkeypatch.setattr(config, "APP_BASE_PATH", "/region/live")
  monkeypatch.setattr(app, "SITE_ICON", "/static/brand.png?x=1&v=2")
  monkeypatch.setattr(app, "SITE_OG_IMAGE", banner)
  page = client.get("/map?auth=private", headers={
    "host": "mesh.example:9443", "x-forwarded-proto": "https, http"
  })
  tags = Card(page.text).tags
  image = f"https://mesh.example:9443/region/live/{expected}"
  assert tags["og:image"] == tags["twitter:image"] == image
  assert tags["twitter:card"] == card
  assert 'href="/region/live/static/brand.png?x=1&amp;v=2"' in page.text


def test_verification_page_shares_only_public_branding(client, monkeypatch):
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", True)
  monkeypatch.setattr(app, "_check_turnstile_auth", lambda request: False)
  monkeypatch.setattr(app, "SITE_OG_IMAGE", "")
  monkeypatch.setattr(app, "SITE_ICON", "/static/brand.png")
  response = client.get(f"/?node={KEY}&auth=private")
  assert 'id="turnstile-container"' in response.text
  tags = Card(response.text).tags
  assert tags.get("og:image") == "https://map.example/static/brand.png"
  assert tags["twitter:image"] == tags["og:image"]
  assert tags["og:title"] == "Test Mesh"
  assert not any(value in str(tags) for value in (NAME, KEY, "private"))


@pytest.mark.parametrize("banner, expected", [
  ("", "/static/brand.png"),
  ("https://cdn.example/share.jpg", "https://cdn.example/share.jpg"),
])
def test_failed_renderer_uses_share_branding(client, monkeypatch, banner,
                                            expected):
  def unavailable(*args, **kwargs):
    raise OSError("no image encoder")

  monkeypatch.setattr(app, "SITE_ICON", "/static/brand.png")
  monkeypatch.setattr(app, "SITE_OG_IMAGE", banner)
  monkeypatch.setattr(app.Image, "new", unavailable)
  response = client.get(f"/preview.png?node={KEY}", follow_redirects=False)
  assert response.status_code == 302
  assert response.headers["location"] == expected


@pytest.mark.parametrize("banner", ["data:,logo", "https://[", "file:/icon"])
def test_unusable_banner_keeps_public_icon(client, monkeypatch, banner):
  monkeypatch.setattr(app, "SITE_ICON", "https://cdn.example/site.png")
  monkeypatch.setattr(app, "SITE_OG_IMAGE", banner)
  tags = Card(client.get("/").text).tags
  assert tags["og:image"] == "https://cdn.example/site.png"
  assert tags["twitter:card"] == "summary"


@pytest.mark.parametrize("path", ["/", "/map"])
def test_brand_urls_are_not_template_input(client, monkeypatch, path):
  icon = "https://cdn.example/logo.png?v={{PROD_TOKEN}}&build=1"
  monkeypatch.setattr(app, "SITE_ICON", icon)
  monkeypatch.setattr(app, "SITE_OG_IMAGE", "")
  page = client.get(path)
  tags = Card(page.text).tags
  assert tags["og:image"] == tags["twitter:image"] == icon
  assert 'href="https://cdn.example/logo.png?v={{PROD_TOKEN}}&amp;build=1"' in (
    page.text
  )


@pytest.mark.parametrize("path", ["/", "/map"])
def test_direct_link_card(client, path):
  response = client.get(
    path, params={"node": KEY.lower(), "auth": "private", "layer": "topo"}
  )
  assert response.status_code == 200
  tags = Card(response.text).tags
  assert tags["og:image"] == f"https://map.example/preview.png?node={KEY}"
  assert tags["twitter:image"] == tags["og:image"]
  assert tags["og:image:secure_url"] == tags["og:image"]
  assert tags["og:image:width"] == "1200"
  assert tags["og:image:height"] == "630"
  assert tags["twitter:card"] == "summary_large_image"
  assert tags["og:url"] == f"https://map.example{path}?node={KEY}"
  assert tags["og:title"] == tags["twitter:title"] == f"{NAME} | Test Mesh"
  assert "test-secret" not in str(tags)
  assert '<title>Test Mesh</title>' in response.text


def test_map_png_from_exact_key(client, monkeypatch):
  # Both link types must feed the same center, zoom and style to the renderer.
  image = BytesIO()
  Image.new("RGB", (256, 256), (20, 23, 29)).save(image, "PNG")
  fetched = []

  async def tile(self, url):
    fetched.append(url)
    return app.httpx.Response(200, content=image.getvalue())

  monkeypatch.setattr(app.httpx.AsyncClient, "get", tile)
  monkeypatch.setattr(app, "CARTO_BASEMAP_KEY", "")
  app.devices["BB" * 32] = DeviceState(
    "BB" * 32, 42.25, -71.19, time.time(), name="Nearby"
  )
  hdr = client.head(f"/preview.png?node={KEY}")
  assert hdr.status_code == 200 and not hdr.content and not fetched
  assert unquote(hdr.headers["x-meshmap-node-label"]) == NAME
  assert hdr.headers["cache-control"] == "no-store"
  direct = client.get(f"/preview.png?node={KEY.lower()}")
  assert direct.status_code == 200
  assert direct.headers["content-type"] == "image/png"
  assert fetched
  tiles = fetched.copy()
  fetched.clear()
  normal = client.get(
    "/preview.png?lat=42.25&lon=-71.2&zoom=13&marker=blue&theme=dark"
  )
  assert tiles == fetched
  assert direct.content == normal.content
  with Image.open(BytesIO(direct.content)) as card:
    assert card.size == (1200, 630)
    assert card.getpixel((600, 315)) == (0, 123, 255)
    assert (86, 198, 255) in {color for _, color in card.getcolors()}
    monkeypatch.setattr(app, "BLOCKED_NAME_SYMBOL_FILTER_ENABLED", True)
    monkeypatch.setattr(app, "BLOCKED_NAME_SYMBOLS", ["Nearby"])
    hidden = client.get(f"/preview.png?node={KEY}")
    with Image.open(BytesIO(hidden.content)) as filtered:
      assert (86, 198, 255) not in {color for _, color in filtered.getcolors()}


@pytest.mark.parametrize("invalid", ["AB12", "Z" * 64, KEY + "0", "00" * 32])
def test_no_partial_or_unknown_lookup(client, invalid):
  url = f"/preview.png?node={invalid}"
  assert client.head(url).status_code == client.get(url).status_code == 404
  assert Card(client.get(f"/?node={invalid}").text).tags["og:title"] == (
    "Test Mesh"
  )


@pytest.mark.parametrize("hidden", [
  "blocked", "outside", "nan", "missing", "polar", "zero", "stale"
])
def test_non_displayable_targets_do_not_render(client, monkeypatch, hidden):
  target = app.devices[KEY]
  if hidden == "blocked":
    monkeypatch.setattr(app, "BLOCKED_NAME_SYMBOL_FILTER_ENABLED", True)
    monkeypatch.setattr(app, "BLOCKED_NAME_SYMBOLS", ["Hill"])
  elif hidden == "stale":
    del app.devices[KEY]
    monkeypatch.setattr(app, "device_names", {KEY: NAME})
  else:
    target.lat, target.lon = {
      "outside": (-40, -71), "nan": (42, float("nan")), "missing": (42, None),
      "polar": (90, -71), "zero": (0, 0),
    }[hidden]
  tags = Card(client.get(f"/?node={KEY}").text).tags
  assert tags["og:image"] == "https://cdn.example/icon.png"
  assert NAME not in str(tags)
  assert client.get(f"/preview.png?node={KEY}").status_code == 404
  assert client.head(f"/preview.png?node={KEY}").status_code == 404


def test_label_escaping_and_ambiguous_key(client, monkeypatch):
  app.devices[KEY].name = '{{PROD_TOKEN}}"><script>alert(1)</script>\r\nHill'
  page = client.get(f"/map?node={KEY}&token=forbidden")
  assert '<script>alert(1)' not in page.text
  t = Card(page.text).tags
  assert "{{PROD_TOKEN}}" in t["og:title"] and "test-secret" not in str(t)
  assert "forbidden" not in str(t)
  doubled = f"?node={KEY}&node={KEY}"
  assert client.get("/preview.png" + doubled).status_code == 404
  assert "preview.png" not in Card(client.get("/" + doubled).text).tags[
    "og:image"
  ]


def test_turnstile_precedes_public_key_lookup(client, monkeypatch):
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", True)
  monkeypatch.setattr(app, "_check_turnstile_auth", lambda request: False)
  assert NAME not in client.get(f"/?node={KEY}").text
  for method in (client.get, client.head):
    assert method(f"/preview.png?node={KEY}").status_code == 401


def test_canonical_subpath_and_lowercase_state(client, monkeypatch):
  import config

  monkeypatch.setattr(config, "APP_BASE_PATH", "/region/map")
  monkeypatch.setattr(app, "devices", {KEY.lower(): app.devices[KEY]})
  app.devices[KEY.lower()].name = "Tower 🗼"
  page = client.get(f"/map?node={KEY}&lat=1&lon=1&zoom=2")
  tags = Card(page.text).tags
  assert tags["og:title"] == "Tower 🗼 | Test Mesh"
  assert tags["og:url"] == f"https://map.example/region/map/map?node={KEY}"
  assert tags["og:image"] == (
    f"https://map.example/region/map/preview.png?node={KEY}"
  )
  header = client.head(f"/preview.png?node={KEY}")
  assert unquote(header.headers["x-meshmap-node-label"]) == "Tower 🗼"


def test_unknown_and_coordinate_shares_keep_fallbacks(client):
  tags = Card(client.get("/?node=abc").text).tags
  assert tags["og:image"] == "https://cdn.example/icon.png"
  tags = Card(client.get("/map?lat=42.25&lon=-71.2&zoom=8").text).tags
  assert tags["og:image"] == (
    "https://map.example/preview.png?lat=42.25&lon=-71.2&zoom=8"
    "&marker=blue&theme=dark"
  )
  assert tags["og:image:secure_url"] == tags["og:image"]
  assert tags["og:title"] == "Test Mesh"
