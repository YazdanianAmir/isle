// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import fs from 'node:fs';
const src=fs.readFileSync(new URL('../../gnome-extension/src/weatherGraph.js',import.meta.url),'utf8').replace(/^import .*;\n/gm,'');
const stub=`const GObject={registerClass:c=>c}; const St={BoxLayout:class{add_child(){}},Widget:class{},Icon:class{}}; const Clutter={LayoutManager:class{},ActorAlign:{CENTER:1}}; const VERTICAL={}; const label=(text,style,props={})=>({...props,text,style}); const px=n=>n;
const Cairo={LinearGradient:class {constructor(...coords){this.coords=coords;this.stops=[];}addColorStopRGBA(...args){this.stops.push(args);}}};\n`;
const {orderedHours,plotPoints,annotations,thermalColors,WeatherGraph}=await import('data:text/javascript;base64,'+Buffer.from(stub+src).toString('base64'));
const h=(time,value)=>({time,temp:Math.round(value),value,labelTime:'12:30'});
const hours=orderedHours([h(0,-3),h(3600,1),h(10800,8),h(14400,4),h(21600,-1)]);
const points=plotPoints(hours,500,68,38,10);
const colors=thermalColors(points);
assert.deepEqual(colors[0],[0.48,0.77,1]);
assert.deepEqual(colors[2],[1,0.8,0.48]);
assert.deepEqual(thermalColors(plotPoints([h(0,10),h(10,10)],500,68,38,10)),[[.78,.91,.96],[.78,.91,.96]]);
assert.deepEqual(thermalColors([]),[]);
const near=thermalColors(plotPoints([h(0,10),h(1,10.01)],500,68,38,10));
assert.ok(near[1].every((x,i)=>Math.abs(x-near[0][i])<.01));
assert.ok(colors.flat().every(n=>n>=0&&n<=1));

// Display units do not affect Overview geometry or the weather palette.
const mild = [3, 3, 5].map((celsius, i) => ({...h(i * 3600, celsius), celsius}));
const fahrenheit = mild.map(sample => ({...sample,
    temp:Math.round(sample.celsius * 1.8 + 32), value:sample.celsius * 1.8 + 32}));
const mildPlot = plotPoints(mild,500,68,38,10,true);
const fahrenheitPlot = plotPoints(fahrenheit,500,68,38,10,true);
assert.deepEqual(fahrenheitPlot.map(({x,y})=>[x,y]),mildPlot.map(({x,y})=>[x,y]));
assert.equal(mildPlot[0].y-mildPlot.at(-1).y,12);
const mildColors = thermalColors(mildPlot,true);
assert.deepEqual(thermalColors(fahrenheitPlot,true),mildColors);
assert.ok(mildColors.every(([red,,blue])=>blue>red));
// From 3°C to 5°C the palette travels one ninth of the blue-to-pearl segment.
const expectedColorChange = [0.3, 0.14, -0.04].map(channel => channel / 9);
const colorChange = mildColors.at(-1).map((channel,i) => channel - mildColors[0][i]);
assert.ok(colorChange.every((channel,i) => Math.abs(channel-expectedColorChange[i]) < 1e-9));

const freezing = plotPoints([h(0,-12),h(3600,-12)],500,68,38,10,true);
assert.ok(freezing.every(point=>point.y===34));
assert.deepEqual(thermalColors(freezing,true),[[.48,.77,1],[.48,.77,1]]);
const wide = plotPoints([h(0,-10),h(43200,34)],500,68,38,10,true);
assert.deepEqual(wide.map(point=>point.y),[58,10]);
assert.deepEqual(thermalColors(wide,true),[[.48,.77,1],[1,.8,.48]]);
function paint(hours,width=500,height=68) {
  const gradients=[],calls=[];
  const cr=new Proxy({}, {get:(_,name)=>(...args)=>{calls.push([name,...args]);if(name==='setSource')gradients.push(args[0]);}});
  WeatherGraph.prototype._paint.call({_hours:hours,_markers:annotations(hours).map(hour=>({hour}))},{get_context:()=>cr,get_surface_size:()=>[width,height]});
  assert.equal(calls.at(-1)[0],'$dispose');
  return {gradients,calls};
}
const {gradients,calls}=paint(hours);
assert.equal(gradients.length,4);
assert.deepEqual(gradients[0].coords,[0,0,0,68]);
for(const [i,g] of gradients.slice(1).entries()){
  assert.deepEqual(g.coords,[38,0,462,0]);
  assert.equal(g.stops.length,hours.length);
  for(const [j,s] of g.stops.entries()){
    assert.equal(s[0],hours[j].time/hours.at(-1).time);
    assert.deepEqual(s.slice(1,4),colors[j]);
    assert.equal(s[4],[.055,.13,.98][i]);
  }
}
assert.equal(calls.filter(c=>c[0]==='curveTo').length,(hours.length-1)*4);
assert.equal(calls.filter(c=>c[0]==='arc').length,annotations(hours).length*4);
assert.equal(paint([]).calls.length,1);
assert.equal(paint([h(0,5)]).gradients.length,0);
assert.equal(paint(hours,0).calls.length,1);
const emptyGraph={_hours:[],_markers:[],_plot:{queue_repaint(){},visible:false},_strip:{children:[],destroy_all_children(){this.children=[];},add_child(child){this.children.push(child);},queue_relayout(){},visible:false}};
WeatherGraph.prototype.setHours.call(emptyGraph,[]);
assert.equal(emptyGraph._plot.visible,true);assert.equal(emptyGraph._strip.visible,true);
assert.equal(emptyGraph._strip.children.length,2);
assert.equal(emptyGraph._strip.children[0].opacity,0);
assert.equal(emptyGraph._strip.children[1].text,'No hourly forecast available');
console.log('Luminous graph: actual paint method, all forecast stops, flat and near-flat palette, timestamp alignment, sparse marker halos, empty/single/zero-width geometry and context disposal passed.');

// Exercise the exact generated installed graph, with fractional font measurements
// and fractional container edges. No GTK/Clutter compositor is present here.
const safeStub=`let scale=1; export function setScale(n){scale=n;} const px=n=>n*scale; const GObject={registerClass:c=>c}; const St={BoxLayout:class{}}; const Clutter={LayoutManager:class{},ActorBox:{new:(x1,y1,x2,y2)=>({x1,y1,x2,y2})}};\n`;
const safe=await import('data:text/javascript;base64,'+Buffer.from(safeStub+src).toString('base64'));
const layout=new safe.ForecastMarkerLayout();
const box=(w,h,x=.25,y=.75)=>({x1:x,y1:y,get_width:()=>w,get_height:()=>h});
const emptyCell={_weatherEmpty:true,get_preferred_width:()=>[80,120],get_preferred_height:()=>[24,28],allocate(box){this.box=box;}};
const referenceCell={get_preferred_width:()=>[40,40],get_preferred_height:()=>[49,49],allocate(box){this.box=box;}};
const emptyStrip={get_children:()=>[referenceCell,emptyCell]};
const [emptyHeight]=layout.vfunc_get_preferred_height(emptyStrip,300);
assert.equal(emptyHeight,51);
layout.vfunc_allocate(emptyStrip,box(300,emptyHeight,2,3));
assert.deepEqual(referenceCell.box,{x1:2,y1:3,x2:2,y2:3});
assert.ok(emptyCell.box.x1>=2&&emptyCell.box.x2<=302&&emptyCell.box.y1>=3&&emptyCell.box.y2<=3+emptyHeight);
const series=Array.from({length:6},(_,i)=>h(i*3600,i));
for(const scale of [1,1.25,2]){
  safe.setScale(scale);
  const naturalWidth=33.2*scale,naturalHeight=49.4*scale;
  const cells=series.map(hour=>({_forecastHour:hour,get_preferred_width:()=>[naturalWidth,naturalWidth],get_preferred_height:()=>[naturalHeight,naturalHeight],allocate(b){this.box=b;}}));
  const container={get_children:()=>cells};
  const wanted=Math.ceil(naturalHeight)+Math.ceil(2*scale);
  assert.deepEqual(layout.vfunc_get_preferred_height(container,500*scale),[wanted,wanted]);
  const b=box(500*scale+.3,wanted+4);
  layout.vfunc_allocate(container,b);
  for(const [i,c] of cells.entries()){
    assert.equal(c.opacity,255);
    assert.ok(Object.values(c.box).every(Number.isInteger));
    assert.ok(c.box.x2-c.box.x1>=naturalWidth+1);
    assert.ok(c.box.y2-c.box.y1>=naturalHeight+1);
    assert.ok(c.box.x1>=b.x1 && c.box.y1>=b.y1 && c.box.x2<=b.x1+b.get_width() && c.box.y2<=b.y1+b.get_height());
    const expected=b.x1+38*scale+i/5*(b.get_width()-76*scale);
    assert.ok(Math.abs((c.box.x1+c.box.x2)/2-expected)<=1.5);
  }
  layout.vfunc_allocate(container,box(150*scale,wanted+4));
  assert.ok(cells.some(c=>c.opacity===0));
  layout.vfunc_allocate(container,b);
  assert.ok(cells.every(c=>c.opacity===255));
}
assert.ok(src.includes("style: 'padding: 1px 1px 2px;'"));
// Sparse labels still follow elapsed time in both graph modes.
const uneven = [9, 11, 13, 15, 18].map(time => h(time * 3600000, 25 + time / 3));
safe.setScale(1);
for (const overview of [false, true]) {
  const plotted = safe.plotPoints(uneven,500,68,38,10,overview);
  const cells = uneven.map(hour => ({
    _forecastHour:hour, get_preferred_width:()=>[38,38], get_preferred_height:()=>[49,49],
    allocate(b){this.box=b;},
  }));
  layout.vfunc_allocate({get_children:()=>cells},box(500,51,0,0));
  assert.ok(plotted.at(-1).x - plotted.at(-2).x > 1.49 * (plotted[1].x - plotted[0].x));
  for (const [i, cell] of cells.entries()) {
    assert.equal(cell.opacity,255);
    assert.ok(Math.abs((cell.box.x1 + cell.box.x2) / 2 - plotted[i].x) <= 0.5);
  }
  cells[0].get_preferred_width = () => [90,90];
  layout.vfunc_allocate({get_children:()=>cells},box(500,51,0,0));
  assert.equal(cells[0].opacity,0);
  assert.ok(cells.slice(1).every(cell=>cell.opacity===255));
}
console.log('Forecast labels: full natural size plus margin, integral allocation boxes, six marker alignments, UI scales, narrow/re-expanded layouts passed.');
