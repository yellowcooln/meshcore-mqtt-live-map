import json
from pathlib import Path
import subprocess

import app
import state


def test_battery_receipt(monkeypatch):
  monkeypatch.setattr(app, "BATTERYINFO", True)
  monkeypatch.setattr(state, "battery_reports", {})
  topic = "meshcore/LAB/ABC/status"
  valid = b'{"stats":{"battery_mv":4123}}'
  record = app._record_mqtt_presence
  record(topic, valid, 10, retained=True)
  assert not state.battery_reports
  event = record(topic, valid, 20)
  assert event["first_battery"] is True
  assert event["battery_mv"] == 4123
  assert event["battery_received_ts"] == 20
  for value in (None, True, 0, -1, 65535, 90000, "3900", 3.8):
    raw = json.dumps({"stats": {"battery_mv": value}}).encode()
    record(topic, raw, 30)
  record(topic, b'{"status":"online"}', 40)
  record(topic, valid, 50, retained=True)
  record("meshcore/LAB/ABC/packets", valid, 60)
  node = state.DeviceState("ABC", 1, 2, 3)
  snapshot = app._device_payload("ABC", node)
  assert snapshot["battery_received_ts"] == 20
  assert snapshot["battery_mv"] == 4123
  assert "battery_mv" not in app._mqtt_presence_payload("OTHER")
  assert app._node_api_payload("ABC", node)["battery_voltage"] == 4.123
  assert record(topic, valid, 70)["battery_received_ts"] == 70
  app._evict_device("ABC")
  assert not state.battery_reports


def test_battery_popup():
  js = Path(__file__).parents[1] / "backend/static/app.js"
  code = js.read_text().split("function makePopup(d) {")[1].split("\n}")[0]
  source = js.read_text()
  helpers = source[source.index("function deviceBattery("):
                   source.index("function updateMarkerLabel(")]
  subprocess.run(["node", "-e", helpers + """
const assert = require('node:assert/strict');
const escapeHtml = String, escapeHtmlAttr = String, formatLastContact = String;
const getLastSeenTs = () => 99, deviceShortId = () => 'ABC';
const meshCoreContactTypeForDevice = () => 2, apiPath = String;
const resolveRole = () => 'repeater', isMqttOnline = () => true;
const qrCodeButtonEnabled = false;
function makePopup(d) {
""" + code + """
}
const d = {device_id:'ABC', lat:1, lon:2};
assert(!makePopup(d).includes('Battery'));
const html = makePopup({...d, battery_mv:4123, battery_received_ts:20});
assert(html.includes('4.123 V'));
assert(batteryGraph([[1, 4100], [301, 4050]]).includes('4.050–4.100 V'));
assert.equal(batteryGraph([[1, 4100]]), '');
assert(!html.includes('Received via MQTT'));
assert(html.includes('≈91%'));
for (const [mv, pct] of [[2500,0],[3200,0],[3700,20],[3850,50],
                         [4199,99],[4200,100],[4279,100],[5000,null]]) {
  assert.equal(batteryPercent(mv), pct);
}
assert(!batteryBadgeHtml(12000).includes('%'));
"""], check=True, timeout=10)
