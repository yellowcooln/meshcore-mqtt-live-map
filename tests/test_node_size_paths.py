from pathlib import Path
import subprocess


def test_node_size_scales_existing_and_new_paths():
  source = (Path(__file__).parents[1] / 'backend/static/app.js').read_text()
  js = '\n'.join('function ' + name + source.split('function ' + name, 1)[1].split('\n}', 1)[0] + '\n}'
                 for name in ['nodeStrokeScale(', 'routeStyleForDisplay(', 'markerStyleForRole(',
                              'markerStyleForDevice(', 'updateNodeSizeUi(', 'setNodeMarkerRadius('])
  subprocess.run(['node', '-e', js + """
const assert = require('node:assert/strict');
let nodeMarkerRadius = 8, arcadeModeEnabled = false;
const resolveRole = () => 'repeater', isMqttOnline = d => d.online;
const NODE_RADIUS_MIN = 2, NODE_RADIUS_MAX = 28;
const clampNumber = (n,lo,hi) => Math.max(lo,Math.min(hi,n));
const nodeSizeInput = null, nodeSizeValue = null, refreshOnlineMarkers = () => {};
const props = new Map();
const document = {documentElement:{style:{setProperty:(k,v)=>props.set(k,v)}}};
const line = {opacity:0,setStyle(style){Object.assign(this,style)}};
const routeLines = new Map([[1,{line,payloadType:4,routeMode:'fanout'}]]);
for (const [size, fan, direct, edge] of [[2,1,1,.5],[4,2,2,1],[6,3,3,1.5],
     [8,4,5,2],[12,5,6,2.5],[16,6,7,3],[28,6,7,3]]) {
  setNodeMarkerRadius(size,false);
  const style = routeStyleForDisplay(4,'fanout');
  assert.equal(style.weight,fan);
  assert.equal(routeStyleForDisplay(8,'direct').weight,direct);
  assert.equal(markerStyleForDevice({}).weight,edge);
  assert.equal(line.weight,fan);
  assert.equal(line.opacity,0);
  assert.equal(line.dashArray,style.dashArray);
  const cycle = style.dashArray.split(' ').map(Number).reduce((a,b)=>a+b);
  assert.equal(parseFloat(props.get('--route-dash-shift')), -cycle);
  if (size === 8) {
    assert.equal(style.dashArray,'12 18');
    assert.equal(markerStyleForDevice({online:true}).weight,3);
    assert.equal(routeStyleForDisplay(2,'direct',true).weight,2.5);
  }
  if (size === 2) assert.equal(style.dashArray,'3 4.5');
}
"""], check=True, timeout=5)
