"""Execute actual Route Details rendering at the provider URL boundary."""

import json
import subprocess
from pathlib import Path

import pytest


APP_JS = Path(__file__).resolve().parents[1] / "backend/static/app.js"


def _render_links(beacon="", corescope="", analyzer="", prefix=""):
  source = APP_JS.read_text()
  start = source.index("function normalizeCoreScopeBaseUrl(")
  end = source.index("function setPeersStatus(", start)
  script = r"""
const assert = require('node:assert/strict');
const beaconUrl = BEACON, coreScopeUrl = CORESCOPE, packetAnalyzerUrl = ANALYZER;
const apiPath = path => PREFIX + path;
const cleanConfigValue = value => String(value || '').trim().replace(/^\{\{[^{}]+\}\}$/, '');
const escapeHtmlAttr = value => String(value ?? '').replaceAll('&', '&amp;')
  .replaceAll('"', '&quot;').replaceAll("'", '&#39;')
  .replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const escapeHtml = escapeHtmlAttr;
const routeMatchesPacketFilter = () => true, routeMatchesByteFilter = () => true, routeMatchesNodeFilter = () => true;
let activeRouteDetailsMeta, activeRouteDetailsId;
const routeDetailsPanel = null, routeDetailsTotal = null;
const element = () => ({children: [], innerHTML: '', append(...v) {this.children.push(...v);},
  appendChild(v) {this.children.push(v);}});
const routeDetailsTitle = element(), routeDetailsContent = element();
const document = {createTextNode: text => ({text}), createElement: element};
const stringHashColor = () => '#123456', layoutSidePanels = () => {};
const deviceLabelFromId = id => id, formatDistanceUnits = () => '1 km';
PRODUCTION
showRouteDetails({id: 'ab'.repeat(8) + ':observer', message_hash: 'AB'.repeat(8),
  hop_count: 0, points: [{point_id: 'AB'.repeat(32), point_label: 'Test & <Repeater>'}]});
const link = routeDetailsTitle.children.find(child => child.href);
console.log(JSON.stringify({packet: link?.href || '', packetTarget: link?.target,
  hop: routeDetailsContent.children[0].innerHTML}));
"""
  replacements = {
    "BEACON": beacon, "CORESCOPE": corescope, "ANALYZER": analyzer,
    "PREFIX": prefix,
  }
  for token, value in replacements.items():
    script = script.replace(token, json.dumps(value), 1)
  script = script.replace("PRODUCTION", source[start:end], 1)
  result = subprocess.run(
    ["node", "-e", script], capture_output=True, text=True, timeout=15)
  assert result.returncode == 0, result.stderr
  return json.loads(result.stdout)


@pytest.mark.parametrize("prefix", ["", "/socal"])
def test_beacon_uses_existing_packet_and_hop_link_locations(prefix):
  links = _render_links(
    beacon="https://beacon.example/", corescope="https://core.example",
    prefix=prefix,
  )
  assert links["packet"] == (
    "https://beacon.example/?tab=Packets&hash=" + "ab" * 8 + "&analyze=1")
  assert links["packetTarget"] == "_blank"
  assert f'href="{prefix}/beacon/node/{"ab" * 32}"' in links["hop"]
  assert "in Beacon" in links["hop"]
  assert 'target="_blank" rel="noopener"' in links["hop"]
  assert "Test &amp; &lt;Repeater&gt;" in links["hop"]


@pytest.mark.parametrize("beacon", [
  "", "{{BEACON_URL}}", "javascript:alert(1)", "//beacon.example",
])
def test_unconfigured_or_invalid_beacon_preserves_corescope(beacon):
  links = _render_links(beacon=beacon, corescope="https://core.example/#/")
  assert links["packet"] == "https://core.example/#/packets/" + "ab" * 8
  assert f'href="https://core.example/#/nodes/{"ab" * 32}"' in links["hop"]
  assert "in CoreScope" in links["hop"]


def test_beacon_preserves_base_path_and_region_but_replaces_old_selection():
  links = _render_links(
    beacon="https://beacon.example/radio/?iata=BOS&node=old&hash=old&view=observer")
  assert links["packet"] == (
    "https://beacon.example/radio/?iata=BOS&tab=Packets&hash=" +
    "ab" * 8 + "&analyze=1")


def test_explicit_legacy_packet_analyzer_retains_precedence():
  links = _render_links(
    beacon="https://beacon.example", corescope="https://core.example",
    analyzer="https://legacy.example/?packet=",
  )
  assert links["packet"] == "https://legacy.example/?packet=" + "AB" * 8
  assert "in Beacon" in links["hop"]


def test_no_integration_keeps_route_labels_as_plain_text():
  links = _render_links()
  assert links["packet"] == ""
  assert "<a " not in links["hop"]
  assert "Test &amp; &lt;Repeater&gt;" in links["hop"]
