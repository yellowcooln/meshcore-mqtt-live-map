import json
import subprocess
from pathlib import Path

import pytest


APP_JS = Path(__file__).resolve().parents[1] / "backend/static/app.js"


@pytest.mark.parametrize("footer_height", [0, 17, 34, 51])
def test_mobile_panels_clear_map_attribution(footer_height):
  source = APP_JS.read_text(encoding="utf-8")
  start = source.index("function layoutSidePanels(")
  end = source.index("\nfunction setToolPanelCollapsed", start)
  script = f"""
const assert = require('node:assert/strict');
const makePanel = () => ({{
  style: {{}}, offsetHeight: 200,
  classList: {{contains: () => true}}
}});
const losPanel = makePanel(), propPanel = makePanel(), peersPanel = makePanel();
const weatherPanel = null, historyPanel = null, routeDetailsPanel = null;
const losActive = true, propagationActive = false, peersActive = true;
const radarVisible = false, historyVisible = false;
const window = {{innerHeight: 800, matchMedia: () => ({{matches: true}})}};
const document = {{querySelectorAll: () => [{{
  getBoundingClientRect: () => ({{top: 800 - {footer_height}, bottom: 800,
    width: 320, height: {footer_height}}})
}}]}};
{source[start:end]}
layoutSidePanels();
console.log(JSON.stringify([peersPanel.style.bottom, losPanel.style.bottom]));
"""
  result = subprocess.run(
    ["node", "-e", script], check=True, capture_output=True, text=True
  )
  positions = json.loads(result.stdout)
  inset = max(12, footer_height + 8) if footer_height else 12
  assert positions == [f"{inset}px", f"{inset + 212}px"]


@pytest.mark.parametrize("listener_api", ["modern", "legacy"])
def test_pointer_mode_change_repositions_open_panels(listener_api):
  source = APP_JS.read_text(encoding="utf-8")
  start = source.index("function layoutSidePanels(")
  end = source.index("\nfunction setToolPanelCollapsed", start)
  setup_start = source.index("const attributionContainer =")
  setup_end = source.index("\nif (losProfileSvg)", setup_start)
  script = r"""
const assert = require('node:assert/strict');
const api = LISTENER_API;
const makePanel = () => ({
  style: {}, offsetHeight: 200, classList: {contains: () => true}
});
const losPanel = makePanel(), propPanel = makePanel(), peersPanel = makePanel();
const weatherPanel = null, historyPanel = null, routeDetailsPanel = null;
const losActive = false, propagationActive = false, peersActive = true;
const radarVisible = false, historyVisible = false;
let coarse = false, resizeCalls = 0;
const queries = [], frames = [];
const window = {
  innerHeight: 800,
  matchMedia(query) {
    const listeners = [];
    const media = {media: query,
      get matches() {
        return query.includes('pointer: coarse') ? coarse : true;
      }};
    if (api === 'modern') {
      media.addEventListener = (event, listener) => {
        assert.equal(event, 'change'); listeners.push(listener);
      };
    } else {
      media.addListener = listener => listeners.push(listener);
    }
    queries.push({query, media, listeners});
    return media;
  },
  addEventListener() {}
};
const requestAnimationFrame = callback => {
  frames.push(callback); return frames.length;
};
function positionRouteNodeFilterResults() {resizeCalls++;}
const credit = {getBoundingClientRect: () => (
  {top: 780, width: 320, height: 20})};
const zoom = {getBoundingClientRect: () => coarse
  ? {top: 0, width: 0, height: 0} : {top: 710, width: 32, height: 60}};
const document = {querySelectorAll: () => [zoom, credit]};
const map = {attributionControl: {getContainer: () => credit}};
LAYOUT_SOURCE
STARTUP_SOURCE
layoutSidePanels();
assert.equal(peersPanel.style.bottom, '98px', 'mouse layout clears zoom');
function changePointer(next) {
  coarse = next;
  queries.filter(q => q.query.includes('pointer: coarse')).forEach(q => {
    q.listeners.forEach(listener => listener(
      {matches: q.media.matches, media: q.query}));
  });
  let calls = 0;
  while (frames.length) {
    assert.ok(++calls < 10, 'relayout does not schedule an infinite loop');
    frames.shift()();
  }
}
changePointer(true);
assert.equal(peersPanel.style.bottom, '28px',
  'touch layout reclaims hidden zoom space');
changePointer(false);
assert.equal(peersPanel.style.bottom, '98px',
  'mouse layout reserves visible zoom again');
assert.equal(resizeCalls, 0, 'no synthetic resize or page reload required');
console.log(JSON.stringify({api, bottom: peersPanel.style.bottom}));
"""
  script = script.replace("LISTENER_API", json.dumps(listener_api), 1)
  script = script.replace("LAYOUT_SOURCE", source[start:end], 1)
  script = script.replace("STARTUP_SOURCE", source[setup_start:setup_end], 1)
  result = subprocess.run(
    ["node", "-e", script], capture_output=True, text=True, timeout=10
  )
  assert result.returncode == 0, result.stdout + result.stderr
