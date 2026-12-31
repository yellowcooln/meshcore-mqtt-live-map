import json
from pathlib import Path
import subprocess

import app
import state


def test_publisher_charge(monkeypatch):
  monkeypatch.setattr(app, 'BATTERYINFO', True)
  monkeypatch.setattr(state, 'battery_reports', {})
  topic = 'meshcore/BYU/LAB/status'
  for n, (value, expected) in enumerate([(65, 65), (0, 0), (100, 100), (64.5, 64.5),
      (True, None), ('65', None), (-1, None), (101, None), (None, None), (65, 65)]):
    raw = json.dumps({'stats': {'battery_mv': 3785, 'battery_pct_est': value}}).encode()
    event = app._record_mqtt_presence(topic, raw, 100+n)
    assert event['type'] == 'battery'
    assert event.get('battery_pct_est') == expected
  voltage = b'{"stats":{"battery_mv":3072}}'
  app._record_mqtt_presence(topic, voltage, 120, retained=True)
  assert app._battery_fields('LAB')['battery_pct_est'] == 65
  assert app._record_mqtt_presence(topic, voltage, 121).get('battery_pct_est') is None
  assert app._record_mqtt_presence(topic, b'{"stats":{"battery_pct_est":65}}', 122)['type'] == 'battery'
  assert app._battery_fields('LAB')['battery_received_ts'] == 121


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


def test_telemetry_only_is_bounded_and_not_presence(monkeypatch):
  from types import SimpleNamespace
  monkeypatch.setattr(app, 'BATTERYINFO', True)
  monkeypatch.setattr(app, 'BATTERY_LIMIT', 1)
  monkeypatch.setattr(state, 'battery_reports', {})
  key = 'AB' * 32
  monkeypatch.setattr(app, 'devices', {key: state.DeviceState(key, 1, 2, 3)})
  events = []
  loop = SimpleNamespace(call_soon_threadsafe=lambda fn, event: events.append(event))
  msg = SimpleNamespace(topic=f'meshcore/LAB/{key.lower()}/status',
                        payload=b'{"stats":{"battery_mv":4000}}')
  app._handle_mqtt_message(None, {'loop': loop}, msg)
  assert events[0]['device_id'] == key
  assert events[0]['type'] == 'battery'
  assert app._battery_fields(key.lower())['battery_mv'] == 4000
  for k in (key, key.lower()):
    assert k not in app.mqtt_status_seen and k not in app.seen_devices
  app._record_mqtt_presence('meshcore/LAB/OTHER/status', msg.payload, 2)
  assert len(state.battery_reports) == 1
  assert 'OTHER' not in app.mqtt_status_seen
  app._record_mqtt_presence(msg.topic, b'{"status":"online","stats":{"battery_mv":3900}}', 3)
  assert app.mqtt_status_seen[key] == 3
  assert app._battery_fields(key)['battery_mv'] == 3900


def test_reported_uptime(monkeypatch, tmp_path):
  monkeypatch.setattr(app, 'BATTERYINFO', False)
  monkeypatch.setattr(state, 'uptime_reports', {})
  monkeypatch.setattr(state, 'battery_reports', {})
  key = 'FA' * 32
  topic = f'meshcore/LAB/{key.lower()}/status'
  monkeypatch.setattr(app, 'devices', {key: state.DeviceState(key, 1, 2, 3)})
  monkeypatch.setattr(app, '_within_map_radius', lambda *_: True)
  path = tmp_path / 'state.json'
  monkeypatch.setattr(app, 'STATE_FILE', str(path))
  record = app._record_mqtt_presence
  raw = b'{"stats":{"uptime":3633,"battery_mv":3785,"battery_pct_est":65}}'
  record(topic, raw, 10, retained=True)
  assert not state.uptime_reports
  for bad in (-1, True, '123', 1.5, None, 2**32):
    record(topic, json.dumps({'stats': {'uptime': bad}}).encode(), 11)
  assert not state.uptime_reports
  event = record(topic, raw, 12)
  assert event['uptime_secs'] == 3633 and 'battery_mv' not in event
  assert key not in app.mqtt_status_seen and key not in app.mqtt_seen
  assert app._device_payload(key, app.devices[key])['uptime_secs'] == 3633
  path.write_text(json.dumps(app._serialize_state()))
  state.uptime_reports.clear()
  app._load_state()
  assert app._mqtt_presence_payload(key)['uptime_secs'] == 3633
  assert record(topic, b'{"stats":{"uptime_secs":0,"uptime":9}}', 13)['uptime_secs'] == 0
  assert record(topic, b'{"status":"online","stats":{"uptime_secs":10}}', 14)['uptime_secs'] == 10
  assert app.mqtt_status_seen[key] == 14
  app._evict_device(key)
  assert not state.uptime_reports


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
assert(!makePopup(d).includes('uptime'));
for (const [uptime_secs, label] of [[0,'0s'],[42,'42s'],[61,'1m'],[3633,'1h 0m'],[573720,'6d 15h 22m']]) {
  assert(makePopup({...d,uptime_secs}).includes(`Last reported uptime: ${label}<br/>`));
}
const html = makePopup({...d, battery_mv:4123, battery_received_ts:20});
assert(html.includes('4.123 V'));
assert(batteryGraph([[1, 4100], [301, 4050]]).includes('4.050–4.100 V'));
assert.equal(batteryGraph([[1, 4100]]), '');
assert(batteryGraph([[1, 4100], [301, 4050]]).includes('Min 4.050 V · Max 4.100 V'));
assert(batteryGraph([[1, 4100], [301, 4050]]).includes('<time'));
assert(!html.includes('Received via MQTT'));
assert(html.includes('≈91%'));
assert(makePopup({...d,battery_mv:3785,battery_pct_est:65}).includes('3.785 V · ≈65%'));
assert(batteryBadgeHtml(3072,6).includes('>6%</span>'));
assert(batteryBadgeHtml(3785,0).includes('>0%</span>'));
assert(batteryBadgeHtml(3785,65).includes('>65%</span>'));
assert(batteryBadgeHtml(3785).includes('>≈37%</span>'));
assert(batteryBadgeHtml(12600).includes('>12.600 V</span>'));
assert(batteryBadgeHtml(3785,65).includes('charge-high'));
for (const bad of [null, undefined, true, '65', -1, 101]) assert(batteryBadgeHtml(3785,bad).includes('≈37%'));
for (const [mv, pct] of [[2500,0],[3200,0],[3700,20],[3850,50],
                         [4199,99],[4200,100],[4279,100],[5000,null]]) {
  assert.equal(batteryPercent(mv), pct);
}
assert(!batteryBadgeHtml(12000).includes('%'));
"""], check=True, timeout=10)
