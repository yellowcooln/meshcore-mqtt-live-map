from pathlib import Path
import subprocess

SOURCE = (Path(__file__).parents[1] / 'backend/static/app.js').read_text()


def test_packet_type_labels_and_filter():
  js = '\n'.join('function ' + name + SOURCE.split('function ' + name, 1)[1].split('\n}', 1)[0] + '\n}'
                 for name in ['payloadTypeLabel(', 'routeMatchesPacketFilter('])
  subprocess.run(['node', '-e', js + """
const assert = require('node:assert/strict');
const routePacketSelect = {value:''};
for (const [payload_type, name] of [[6,'GroupData'],[8,'Path'],[9,'Trace'],[10,'Multipart']]) {
  assert.equal(payloadTypeLabel(payload_type),name);
  assert(routeMatchesPacketFilter({payload_type}));
  routePacketSelect.value = String(payload_type);
  assert(routeMatchesPacketFilter({payload_type}));
  assert(!routeMatchesPacketFilter({payload_type:4}));
  routePacketSelect.value = '';
}
"""], check=True, timeout=5)


def test_radar_removed_after_leaflet_tile_ready_returns():
  js = SOURCE[SOURCE.index('function stopRadarPreload('):
              SOURCE.index('async function refreshRadarLayer(')]
  subprocess.run(['node', '-e', js + """
const assert = require('node:assert/strict');
let attached = false, done, radarPreloadTimeout, radarPreloading = false;
const radarVisible = false, weatherRadarLayerEnabled = true, window = globalThis;
const radarLayerGroup = {addTo(){ attached = true; }};
const map = {hasLayer(){return attached},removeLayer(){attached = false;}};
const radarLayer = {setOpacity(){},once(_, cb){done = cb},off(){}};
startRadarPreload();
done();
assert.equal(attached, true);
queueMicrotask(() => assert.equal(attached, false));
"""], check=True, timeout=6)


def test_voltage_and_online_filters_intersect():
  js = SOURCE[SOURCE.index('function devicePassesNodeFilters('):
              SOURCE.index('function shouldShowDeviceOnMap(')]
  js += SOURCE[SOURCE.index('function deviceBattery('):SOURCE.index('function batteryPercent(')]
  subprocess.run(['node', '-e', js + """
const assert = require('node:assert/strict');
const isMqttOnline = d => d.online;
let batteryOnlyVisible = true, mqttOnlyVisible = false;
assert(!devicePassesNodeFilters({online:true}));
assert(devicePassesNodeFilters({battery_mv:4000}));
mqttOnlyVisible = true;
assert(!devicePassesNodeFilters({online:false,battery_mv:4000}));
assert(devicePassesNodeFilters({online:true,battery_mv:4000}));
"""], check=True, timeout=6)
