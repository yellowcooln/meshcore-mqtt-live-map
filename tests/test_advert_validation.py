"""Real worker regressions; no MQTT/lifespan/persistence writer started.

Set MESHCORE_TEST_NODE_MODULES to the pinned package installation if needed.
Signed replay fixture from the investigation; no private key retained.
"""
import ast
import asyncio
import base64
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest
import decoder

VALID = "110073cec45732499f3685e9001122822e4a303f13a79972b4165442c8188e0a3fd2984ec26a9a61988772531b275df43cdde75027906d3a22ee0f4d3dba44ac5a6c78544f4dcff9c7052a483a8a0245d24f14eddfb62c63863b5592e65b0e61e6f874874e0a92ae970d022ea6f1f834343232"
UPSTREAM = "11007E7662676F7F0850A8A355BAAFBFC1EB7B4174C340442D7D7161C9474A2C94006CE7CF682E58408DD8FCC51906ECA98EBF94A037886BDADE7ECD09FD92B839491DF3809C9454F5286D1D3370AC31A34593D569E9A042A3B41FD331DFFB7E18599CE1E60992A076D50238C5B8F85757375354522F50756765744D65736820436F75676172"
PUBKEY = "73CEC45732499F3685E9001122822E4A303F13A79972B4165442C8188E0A3FD2"
RECEIVER = "AB" * 32
TOPIC = f"meshcore/TEST/{RECEIVER}/packets"


def mutated(offset):
  raw = bytearray.fromhex(VALID)
  raw[offset] ^= 1
  return raw.hex()


@pytest.fixture
def worker(tmp_path, monkeypatch):
  if not shutil.which("node"):
    pytest.skip("Node runtime required")
  modules = Path(os.environ.get("MESHCORE_TEST_NODE_MODULES",
      str(Path(decoder.__file__).parent / "node_modules")))
  package = modules / "@michaelhart/meshcore-decoder/package.json"
  if not package.exists():
    if "MESHCORE_TEST_NODE_MODULES" in os.environ:
      pytest.fail("Configured packet-decoder test dependency is missing")
    pytest.skip("Install @michaelhart/meshcore-decoder@0.4.0 for real worker tests")
  assert json.loads(package.read_text())["version"] == "0.4.0"
  (tmp_path / "node_modules").symlink_to(modules.resolve(), target_is_directory=True)
  tree = ast.parse(Path(decoder.__file__).read_text())
  fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
            and n.name == "_ensure_node_decoder")
  script = next(ast.literal_eval(n.value) for n in fn.body
                if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "script" for t in n.targets))
  helper = tmp_path / "helper.mjs"
  helper.write_text(script)
  decoder._stop_node_decoder_worker()
  monkeypatch.setattr(decoder, "_node_ready_once", True)
  monkeypatch.setattr(decoder, "NODE_SCRIPT_PATH", str(helper))
  monkeypatch.setattr(decoder, "APP_DIR", str(tmp_path))
  monkeypatch.setattr(decoder, "CHANNEL_SECRETS_FILE", "")
  yield helper
  decoder._stop_node_decoder_worker()


def run_lines(worker, hexes):
  result = subprocess.run(["node", str(worker)],
      input="".join(json.dumps({"hex": h}) + "\n" for h in hexes),
      text=True, capture_output=True, timeout=15, check=True)
  assert not result.stderr
  return [json.loads(line) for line in result.stdout.splitlines()]


def test_worker_rejects_corrupt_then_accepts_valid_in_order(worker):
  bad, good, upstream = run_lines(worker, [mutated(2), VALID, UPSTREAM])
  assert bad.get("invalid_packet") is True
  assert bad["ok"] is False
  assert bad["error"] == "invalid_advert"
  assert not ({"location", "role", "messageHash", "path", "senderName"} & bad.keys())
  assert good["ok"] is True
  assert good["signatureValid"] is True
  assert good["location"] == {"lat": 34.44523, "lon": -118.38101,
                              "name": "4422", "pubkey": PUBKEY}
  assert good["deviceRole"] == 2
  assert upstream["ok"] is True
  assert upstream["signatureValid"] is True


@pytest.fixture
def ingest(worker, monkeypatch):
  import app
  import state
  from collections import deque
  # Replace process-local state in every participating module, preserving aliases.
  for name, value in vars(state).copy().items():
    if not name.startswith("_") and isinstance(value, (dict, list, set, deque)):
      fresh = copy.deepcopy(value) if name == "stats" else type(value)()
      for module in (state, app, decoder):
        if getattr(module, name, None) is value:
          monkeypatch.setattr(module, name, fresh)
  monkeypatch.setattr(state, "state_dirty", False)
  monkeypatch.setattr(app, "MAP_RADIUS_KM", 0)
  monkeypatch.setattr(app, "DEBUG_PAYLOAD", True)
  monkeypatch.setattr(decoder, "DIRECT_COORDS_MODE", "any")
  monkeypatch.setattr(app, "update_queue", asyncio.Queue())
  async def no_broadcast(_):
    pass
  monkeypatch.setattr(app, "_broadcast_payloads", no_broadcast)
  return app


class ImmediateLoop:
  def call_soon_threadsafe(self, fn, *args):
    fn(*args)


def deliver(app, payload, topic=TOPIC):
  app._handle_mqtt_message(None, {"loop": ImmediateLoop()},
      SimpleNamespace(topic=topic, payload=payload))


def authoritative_state(app):
  return copy.deepcopy({name: getattr(app.state, name) for name in (
      "devices", "device_names", "device_roles", "device_role_sources",
      "message_origins", "last_seen_in_advert", "last_seen_in_path",
      "seen_devices", "first_seen_devices", "trails", "routes", "heat_events",
      "node_hash_to_device", "node_hash_candidates", "node_hash_collisions",
      "neighbor_edges", "peer_history_pairs", "route_history_edges",
      "route_history_segments")})


@pytest.mark.parametrize("override", ["origin", "receiver", "none"])
@pytest.mark.parametrize("coords", [False, True])
def test_invalid_ingest_cannot_override_or_mutate_metadata(ingest, override, coords, capsys):
  app = ingest
  # Pre-existing good metadata must never be overwritten by envelope hints.
  app.device_names[PUBKEY] = "trusted"
  app.device_roles[PUBKEY] = "repeater"
  if override != "none":
    target = PUBKEY if override == "origin" else RECEIVER
    app.device_coords[target] = {"lat": 40, "lon": -70}
  before = authoritative_state(app)
  payload = {"raw": mutated(38), "origin_id": PUBKEY, "name": "untrusted",
             "role": "room", "hash": "untrusted-hash", "direction": "rx"}
  if coords:
    payload.update(lat=40, lon=-70)
  deliver(app, json.dumps(payload).encode())
  assert authoritative_state(app) == before
  events = []
  while not app.update_queue.empty():
    events.append(app.update_queue.get_nowait())
  assert all(e["type"] == "mqtt_seen" for e in events), events
  assert app.result_counts.get("invalid_packet") == 1
  assert not app.state.state_dirty or app.mqtt_seen  # independent presence allowed
  assert payload["raw"] not in capsys.readouterr().out


@pytest.mark.parametrize("representation", ["json", "hex", "base64", "binary"])
def test_parser_propagates_invalid_signal_for_all_packet_encodings(worker, representation):
  raw = bytes.fromhex(mutated(2))
  payload = {"json": json.dumps({"raw": raw.hex()}).encode(),
             "hex": raw.hex().encode(), "base64": base64.b64encode(raw),
             "binary": raw}[representation]
  parsed, debug = decoder._try_parse_payload(TOPIC, payload)
  assert parsed is None
  assert debug.get("invalid_packet") is True
  assert debug["result"] == "invalid_packet"
  assert debug["decoded_pubkey"] is None
  assert debug["device_name"] is None
  assert debug["device_role"] is None


def test_invalid_then_valid_reaches_real_broadcaster(ingest):
  app = ingest
  async def replay():
    deliver(app, json.dumps({"raw": mutated(2), "direction": "rx"}).encode())
    assert not app.last_seen_in_advert
    deliver(app, json.dumps({"raw": VALID, "direction": "rx"}).encode())
    task = asyncio.create_task(app.broadcaster())
    try:
      for _ in range(100):
        if app.update_queue.empty():
          break
        await asyncio.sleep(0)
      assert app.update_queue.empty()
      assert set(app.devices) == {PUBKEY}
      node = app.devices[PUBKEY]
      assert (node.name, node.lat, node.lon, node.role) == (
          "4422", 34.44523, -118.38101, "repeater")
      assert set(app.last_seen_in_advert) == {PUBKEY}
    finally:
      task.cancel()
      try:
        await task
      except asyncio.CancelledError:
        pass
  asyncio.run(replay())


def test_genuine_observer_status_direct_coordinates_preserved(ingest):
  app = ingest
  deliver(app, json.dumps({"origin": "Test observer", "lat": 40, "lon": -70,
                          "role": "repeater"}).encode(), TOPIC.replace("packets", "status"))
  events = []
  while not app.update_queue.empty():
    events.append(app.update_queue.get_nowait())
  event = next(e for e in events if e["type"] == "device")
  assert event["data"]["device_id"] == RECEIVER
  assert event["data"]["lat"] == 40
  assert app.device_names[RECEIVER] == "Test observer"


def test_genuine_observer_status_without_coordinates_preserved(ingest):
  app = ingest
  deliver(app, json.dumps({"origin": "Test observer", "role": "repeater",
      "jwt_payload": {"publickey": RECEIVER}}).encode(),
      TOPIC.replace("packets", "status"))
  assert app.device_names[RECEIVER] == "Test observer"
  assert app.device_roles.get(RECEIVER) == "repeater", json.dumps(list(app.debug_last))
  assert not app.result_counts.get("invalid_packet")


@pytest.mark.parametrize("offset", [2, 34, 38, 102, 103, 107, 111])
def test_signed_byte_mutations_never_refresh_existing_device(ingest, offset):
  app = ingest
  app.devices[PUBKEY] = app.state.DeviceState(
      PUBKEY, 34.44523, -118.38101, 123, name="4422", role="repeater")
  app.last_seen_in_advert[PUBKEY] = 123
  before = authoritative_state(app)
  deliver(app, json.dumps({"raw": mutated(offset), "direction": "rx"}).encode())
  assert authoritative_state(app) == before
  assert app.result_counts.get("invalid_packet") == 1
  assert "payload_preview" not in app.debug_last[-1]


@pytest.mark.parametrize("hex_value", ["11", VALID[:80], "not-hex"])
def test_worker_structural_invalidity_is_bounded_and_recoverable(worker, hex_value):
  bad, good = run_lines(worker, [hex_value, VALID])
  assert bad["ok"] is False
  assert bad["invalid_packet"] is True
  assert len(json.dumps(bad)) < 256
  assert "location" not in bad
  assert good["ok"] is True


@pytest.mark.parametrize("fault", ["missing_signature", "verification_exception"])
def test_worker_fails_closed_on_verification_fault(worker, fault):
  # Fault injection only: exercise missing verification status and thrown errors
  # using the actual worker, without substituting fake cryptographic results.
  source = worker.read_text()
  anchor = "  const advert = pickAdvertPayload(decoded);"
  if fault == "missing_signature":
    source = source.replace(anchor,
        "  delete decoded.payload.decoded.signatureValid;\n" + anchor)
  else:
    source = source.replace(anchor,
        "  throw new Error('secret raw packet ' + hex);\n" + anchor)
  worker.write_text(source)
  bad = run_lines(worker, [VALID])[0]
  assert bad["ok"] is False
  assert bad["invalid_packet"] is True
  assert VALID not in json.dumps(bad)
  assert len(json.dumps(bad)) < 256
  assert "location" not in bad


# Path, Trace and Multipart fixtures from meshcore-decoder 0.4.0 tests.
@pytest.mark.parametrize('wire,kind,hops', [
  ('2105F464C77E411279399EFE1942B8A3FFA10F54D9C602FF2C8CF4', 8, ['F4','64','C7','7E','41']),
  ('2102AABB02DEAD11' + 'CD'*16, 8, ['AA','BB']),
  ('201144CCDD4100AB1279399E' + 'CD'*16, 8, ['00AB']),
  ('21820000AB12ABCD1279399E' + 'CD'*16, 8, ['0000AB','12ABCD']),
  ('2202AABB02DEAD11' + 'CD'*16, 8, []),
  ('230102030402AABB02DEAD11' + 'CD'*16, 8, []),
  ('260130A24D89BD0000000000FB', 9, ['FB']),
  ('1902AABB11ABCD' + 'CD'*16, 6, ['AA','BB']),
  ('1A02AABB11ABCD' + 'CD'*16, 6, []),
  ('2A01AA1311223344', 10, []),
  ('2901AA1311223344', 10, ['AA']),
  ('2901AA22C0FFEE', 10, ['AA']),
  ('0D04B891647EBB40BA70', 3, []),
])
def test_wire_routes(ingest, monkeypatch, wire, kind, hops):
  app = ingest
  monkeypatch.setattr(app, 'ROUTE_PAYLOAD_TYPES_SET', {2,4,5,6,8,9,10})
  payload = json.dumps({'raw':wire, 'direction':'rx'}).encode()
  meta = decoder._try_parse_payload(TOPIC, payload)[1]['decoder_meta']
  assert meta and meta['payloadType'] == kind
  deliver(app, payload)
  routes = [e for e in app.update_queue._queue if e.get('type') == 'route']
  assert [r['path_hashes'] for r in routes] == ([hops] if hops else [])
  if routes:
    assert routes[0]['payload_type'] == kind
    assert 'decrypted' not in routes[0] and 'payload' not in routes[0]


@pytest.mark.parametrize('wire', ['2901AA03112233','2101AA127939','1901AA11AA',
                                  '2196' + 'AA'*66 + '1279399E'])
def test_invalid_route_payloads(ingest, wire):
  payload = json.dumps({'raw':wire}).encode()
  assert decoder._try_parse_payload(TOPIC, payload)[1]['result'] == 'invalid_packet'
  deliver(ingest, payload)
  assert not any(e.get('type') == 'route' for e in ingest.update_queue._queue)


@pytest.mark.parametrize('wire,kind', [
  ('2102AABB02DEAD11' + 'CD'*16, 8),
  ('1902AABB11ABCD' + 'CD'*16, 6),
  ('2902AABB1311223344', 10),
])
def test_flood_reaches_live_routes_without_duplicate_lines(ingest, monkeypatch, wire, kind):
  app = ingest
  import state
  import time
  ids = ['AA'*32, 'BB'*32, RECEIVER]
  for index, key in enumerate(ids):
    app.devices[key] = state.DeviceState(key, 42 + index/100, -71, time.time())
  decoder._rebuild_node_hash_map()
  emitted = []
  async def collect(batch):
    emitted.extend(item['route'] for item in batch if item['type'] == 'route')
  monkeypatch.setattr(app, '_broadcast_payloads', collect)
  async def replay():
    task = asyncio.create_task(app.broadcaster())
    try:
      for _ in range(2):
        deliver(app, json.dumps({'raw':wire, 'direction':'rx'}).encode())
      for _ in range(100):
        if len(emitted) == 2 or task.done():
          break
        await asyncio.sleep(.01)
      assert len(emitted) == 2
      assert len(app.routes) == 1
      assert emitted[0]['payload_type'] == kind
      assert emitted[0]['point_ids'] == ids
      assert emitted[0]['hashes'] == ['AA','BB']
    finally:
      task.cancel()
      try:
        await task
      except asyncio.CancelledError:
        pass
  asyncio.run(replay())


def test_short_packet_scope_and_allowlist(ingest, monkeypatch):
  wire = '2901AA1311223344'
  assert not decoder._looks_like_hex(wire)
  raw = bytes.fromhex(wire)
  for payload in [raw, json.dumps({'bytes': list(raw)}).encode(),
                  json.dumps({'raw': base64.b64encode(raw).decode()}).encode()]:
    assert decoder._try_parse_payload(TOPIC, payload)[1]['decoder_meta']['payloadType'] == 10
  assert not decoder._try_parse_payload(TOPIC.replace('/packets', '/status'),
                                        json.dumps({'raw':wire}).encode())[1]['decoder_meta']
  assert decoder._try_parse_payload(TOPIC, wire.encode())[1]['decoder_meta']['payloadType'] == 10
  for field in ['name','public_key','data','payload']:
    assert not decoder._try_parse_payload(TOPIC,json.dumps({field:wire}).encode())[1]['decoder_meta']
  monkeypatch.setattr(ingest, 'ROUTE_PAYLOAD_TYPES_SET', {8,9})
  deliver(ingest, json.dumps({'raw':wire}).encode())
  assert not any(e.get('type') == 'route' for e in ingest.update_queue._queue)


def test_nonadvert_multibyte_routing_and_channel_secret_preserved(ingest, monkeypatch):
  app = ingest
  # Public upstream test fixture (#bot), not a deployment secret.
  secret = "eb50a1bcb3e4e5d7bf69a57c9dada211"
  hex_value = "15833fa002860ccae0eed9ca78b9ab0775d477c1f6490a398bf4edc75240"
  monkeypatch.setattr(decoder, "_load_channel_secrets", lambda: [secret])
  lat, lon, key, name, meta = decoder._decode_meshcore_hex(hex_value)
  assert meta["ok"] is True
  assert meta["signatureValid"] is None
  assert meta["payloadType"] == 5
  assert meta["senderName"] == "Roy B V4"
  assert meta["path"] == ["3FA002", "860CCA", "E0EED9"]
  assert (lat, lon, key, name) == (None, None, None, None)
  deliver(app, json.dumps({"raw": hex_value, "direction": "rx"}).encode())
  events = []
  while not app.update_queue.empty():
    events.append(app.update_queue.get_nowait())
  route = next(e for e in events if e["type"] == "route")
  assert route["path_hashes"] == ["3FA002", "860CCA", "E0EED9"]
  assert route["sender_name"] == "Roy B V4"
  assert app.message_origins[meta["messageHash"]]["sender_name"] == "Roy B V4"
  # Changing secrets in the same persistent worker must update its keystore.
  monkeypatch.setattr(decoder, "_load_channel_secrets", lambda: [])
  undeciphered = decoder._decode_meshcore_hex(hex_value)[4]
  assert undeciphered["ok"] is True
  assert undeciphered["senderName"] is None


def _boundary(monkeypatch, lat, lon, radius_km=50):
  import boundary
  monkeypatch.setattr(boundary, "MAP_BOUNDARY_MODE", "radius")
  monkeypatch.setattr(boundary, "MAP_RADIUS_KM", radius_km)
  monkeypatch.setattr(boundary, "MAP_START_LAT", lat)
  monkeypatch.setattr(boundary, "MAP_START_LON", lon)


def _role_events(app):
  events = []
  while not app.update_queue.empty():
    events.append(app.update_queue.get_nowait())
  return [e for e in events if e.get("type") == "device_role"]


def test_filtered_advert_role_never_lands_on_observer(ingest, monkeypatch):
  app = ingest
  # Map centered far from the advert (34.44523, -118.38101), so the
  # observer hears a sender outside the boundary.
  _boundary(monkeypatch, 38.2919, -122.4580)
  app.devices[RECEIVER] = app.state.DeviceState(
      RECEIVER, 38.32, -122.48, 123, name="observer", role="repeater")
  app.device_roles[RECEIVER] = "repeater"
  deliver(app, json.dumps({"raw": VALID, "origin_id": RECEIVER,
                          "direction": "rx"}).encode())
  assert app.debug_last[-1]["result"] == "filtered_radius"
  assert app.debug_last[-1]["role_target_id"] is None
  assert app.device_roles == {RECEIVER: "repeater"}
  assert app.devices[RECEIVER].role == "repeater"
  assert PUBKEY not in app.devices
  assert not _role_events(app)


def test_filtered_advert_does_not_set_role_on_unknown_observer(ingest,
                                                               monkeypatch):
  app = ingest
  _boundary(monkeypatch, 38.2919, -122.4580)
  deliver(app, json.dumps({"raw": VALID, "direction": "rx"}).encode())
  assert app.debug_last[-1]["result"] == "filtered_radius"
  assert RECEIVER not in app.device_roles
  assert PUBKEY not in app.device_roles


def test_in_boundary_advert_role_still_goes_to_sender(ingest, monkeypatch):
  app = ingest
  _boundary(monkeypatch, 34.44, -118.38)
  app.device_roles[RECEIVER] = "repeater"
  deliver(app, json.dumps({"raw": VALID, "origin_id": RECEIVER,
                          "direction": "rx"}).encode())
  assert app.debug_last[-1]["result"] == "decoded"
  assert app.debug_last[-1]["role_target_id"] == PUBKEY
  assert app.device_roles == {RECEIVER: "repeater", PUBKEY: "repeater"}


def test_role_target_helper_keeps_envelope_fallback():
  import app
  envelope = {"device_role": "room"}
  # No decoded packet: the hint describes the topic origin.
  assert app._role_target_id(envelope, {}, "json_no_packet_blob",
                             RECEIVER) == RECEIVER
  assert app._role_target_id(envelope, {"ok": False}, "decode_failed",
                             RECEIVER) == RECEIVER
  decoded = {"ok": True, "location": {"pubkey": PUBKEY}}
  for result in ("filtered_radius", "filtered_zero_coords"):
    assert app._role_target_id(envelope, decoded, result, RECEIVER) is None
  # A decoded packet always points at its sender, never the observer.
  assert app._role_target_id(envelope, decoded, "coord_override_created",
                             RECEIVER) == PUBKEY
  assert app._role_target_id(
      {"device_role": "companion", "decoded_pubkey": PUBKEY},
      {"ok": True}, "decoded_no_location", RECEIVER) == PUBKEY
