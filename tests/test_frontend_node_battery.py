"""Battery switch: badge on node labels and the menu button's page config."""
import json
import subprocess
from pathlib import Path

import pytest



STATIC = Path(__file__).resolve().parents[1] / "backend/static"
OK = '<span class="node-battery charge-high">4.123 V · ≈91%</span>'


def _label(device, show_labels, show_battery):
  """Run the real label code against a recording marker."""
  source = (STATIC / "app.js").read_text(encoding="utf-8")
  start = source.index("function deviceBattery(")
  end = source.index("\nfunction renderSearchResults(", start)
  script = f"""
const showLabels = {json.dumps(show_labels)};
const showBattery = {json.dumps(show_battery)};
const escapeHtml = value => String(value).replace(/</g, '&lt;');
const deviceDisplayName = d => d.name || 'Unknown';
{source[start:end]}
let tooltip = 'stale';
const marker = {{
  getTooltip: () => tooltip,
  unbindTooltip: () => {{ tooltip = null; }},
  setTooltipContent: html => {{ tooltip = html; }},
  bindTooltip: html => {{ tooltip = html; }},
}};
updateMarkerLabel(marker, {json.dumps(device)});
console.log(JSON.stringify(tooltip));
"""
  result = subprocess.run(
    ["node", "-e", script], check=True, capture_output=True, text=True
  )
  return json.loads(result.stdout)


@pytest.mark.parametrize("show_labels, show_battery, expected", [
  (False, False, None),
  (True, False, "Node &lt;A>"),
  (False, True, OK),
  (True, True, "Node &lt;A> " + OK),
])
def test_label_combines_name_and_battery_badge(
  show_labels, show_battery, expected
):
  device = {"name": "Node <A>", "battery_mv": 4123}
  assert _label(device, show_labels, show_battery) == expected


@pytest.mark.parametrize("device", [
  {"name": "A"},
  {"name": "A", "battery_mv": None},
  {"name": "A", "battery_mv": "85"},
  {"name": "A", "battery_mv": ""},
  {"name": "A", "battery_received_ts": "2026-12-10"},
])
def test_nodes_without_a_usable_percent_get_no_badge(device):
  assert _label(device, False, True) is None
  assert _label(device, True, True) == "A"


@pytest.mark.parametrize("enabled", [True, False])
def test_battery_gate(enabled, monkeypatch):
  import app
  import state
  from fastapi.testclient import TestClient
  monkeypatch.setattr(app, "BATTERYINFO", enabled)
  monkeypatch.setattr(app, "TURNSTILE_ENABLED", False)
  monkeypatch.setattr(state, "battery_reports", {})
  client = TestClient(app.app)
  for path in ("/", "/map"):
    html = client.get(path).text
    assert f'data-battery-info="{str(enabled).lower()}"' in html
  event = app._record_mqtt_presence(
    "meshcore/LAB/GATE/status", b'{"stats":{"battery_mv":4010}}', 1000)
  assert ("battery_mv" in event) is enabled
  assert bool(state.battery_reports) is enabled


def test_history_roundtrip(tmp_path, monkeypatch):
  import app
  import state
  monkeypatch.setattr(app, "BATTERYINFO", True)
  monkeypatch.setattr(state, "battery_reports", {})
  monkeypatch.setattr(app, "devices", {"LAB": state.DeviceState(
    "LAB", 42.3, -71.1, 1700000000)})
  monkeypatch.setattr(app, "_within_map_radius", lambda *_: True)
  path = tmp_path / "state.json"
  monkeypatch.setattr(app, "STATE_FILE", str(path))
  for n in range(60):
    app._record_mqtt_presence("meshcore/LAB/LAB/status",
                              b'{"stats":{"battery_mv":4100}}',
                              1700000000 + n * 300)
  app._record_mqtt_presence("meshcore/LAB/LAB/status",
                            b'{"stats":{"battery_mv":4100,"battery_pct_est":92}}',
                            1700000000 + 59 * 300)
  saved = app._serialize_state()
  path.write_text(json.dumps(saved))
  state.battery_reports.clear()
  app._load_state()
  fields = app._battery_fields("LAB")
  assert len(fields["battery_history"]) == 48
  assert fields["battery_received_ts"] == 1700000000 + 59 * 300
  assert fields["battery_mv"] == 4100
  assert fields["battery_pct_est"] == 92
