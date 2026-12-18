// SPDX-License-Identifier: GPL-3.0-or-later
import fs from 'node:fs';
import assert from 'node:assert/strict';
import vm from 'node:vm';
const extension = new URL('../../gnome-extension/', import.meta.url);
const read = path => fs.readFileSync(new URL(path, extension), 'utf8');
const weather = read('src/weather.js');
let animations=true, failArtwork=false;
const warnings=[];
class Actor {
    constructor(props={}) {Object.assign(this,props);this.children=[];this.transitions=[];this.width??=0;this.height??=0;}
    _init(props){Object.assign(this,props);}
    set icon_name(v){this.name=v;this.art=null;} get icon_name(){return this.name;}
    set gicon(v){this.art=v;this.name=null;} get gicon(){return this.art;}
    set_pivot_point(){} add_child(a){this.children.push(a);} destroy_all_children(){this.children=[];}
    set_style(v){this.style=v;} set_position(x,y){this.x=x;this.y=y;}
    ease(v){this.transitions.push(v);} add_transition(n,v){this.transitions.push(v);}
    remove_all_transitions(){this.transitions=[];} set(v){Object.assign(this,v);}
}
class Keyframe {constructor(props){Object.assign(this,props);}set_from(v){this.from=v;}set_to(v){this.to=v;}set_key_frames(v){this.frames=v;}set_values(v){this.values=v;}}
const St={Widget:Actor,Icon:Actor,Settings:{get:()=>({enable_animations:animations})}};
const Clutter={BinLayout:class{},ActorAlign:{CENTER:1},AnimationMode:{EASE_IN_OUT_SINE:1,LINEAR:2,EASE_IN_QUAD:3},KeyframeTransition:Keyframe};
const ctx={St,Clutter,GObject:{registerClass:c=>c},px:x=>x,Gio:{BytesIcon:{new:b=>{if(failArtwork)throw Error('Artwork load failed');return b;}}},GLib:{Bytes:class{constructor(data){this.data=data;}}},TextEncoder,console:{warn:message=>warnings.push(message)}};
const strip=s=>s.replace(/^import .*;$/gm,'').replaceAll('export ','');
const {Sky,weatherArtwork,setWeatherIllustration,weatherGradient,weatherSurfaceTint}=vm.runInNewContext(strip(weather)+'\n'+strip(read('src/weatherAppearance.js'))+'\n({Sky,weatherArtwork,setWeatherIllustration,weatherGradient,weatherSurfaceTint})',ctx);
const failedSky=new Sky();failedSky._init();
failArtwork=true;
setWeatherIllustration(failedSky,'weather-showers-symbolic',false);
assert.equal(failedSky._icon.icon_name,'weather-showers-symbolic');
assert.equal(failedSky.hasArtwork,false);
assert.match(warnings[0],/Artwork load failed/);
failArtwork=false;
const names=['weather-clear','weather-clear-night','weather-few-clouds','weather-few-clouds-night','weather-overcast','weather-fog','weather-showers','weather-snow','weather-storm'];
for(const name of names){
    const still=weatherArtwork(name), moving=weatherArtwork(name,true);
    assert.match(still,/^<svg/);assert.match(moving,/<\/svg>$/);
    const wet=['weather-showers','weather-snow','weather-storm'].includes(name);
    assert.equal(still!==moving,wet);
    const sky=new Sky();sky._init();sky.width=80;sky.height=80;
    setWeatherIllustration(sky,name,true);const art=sky._icon.gicon;sky.play();
    const dots=sky._particles.children;
    if(wet){
        assert.equal(dots.length,name==='weather-snow'?5:6);
        assert.equal(new Set(dots.map(d=>d.x)).size,dots.length);
        assert.equal(new Set(dots.map(d=>d.transitions[0].duration)).size,dots.length);
        for(const dot of dots){assert.ok(dot.x>=0 && dot.x<80);assert.ok(dot.y+dot.transitions[0].translation_y+7<80);assert.match(dot.style,/background-/);assert.equal(dot.transitions[1].from,0);assert.equal(dot.transitions[1].to,0);}
    }
    if(name==='weather-storm')assert.equal(sky._flash.transitions[0].values[1],65);
    setWeatherIllustration(sky,name,true);assert.equal(sky._icon.gicon,art);assert.equal(sky.playing,true);
    setWeatherIllustration(sky,name,false);assert.equal(sky.playing,false);assert.equal(sky._particles.children.length,0);
    const stillArt=sky._icon.gicon;
    assert.ok(stillArt);
    assert.equal(sky.hasArtwork,true);
    assert.equal(new TextDecoder().decode(stillArt.data),still);
    if(wet)assert.notEqual(stillArt,art);
    sky.play();sky.stop();assert.equal(sky._particles.children.length,0);assert.equal(sky._icon.transitions.length,0);assert.equal(sky._flash.transitions.length,0);
    animations=false;setWeatherIllustration(sky,name,true);sky.play();assert.equal(sky._particles.children.length,0);sky.stop();animations=true;
    assert.equal(sky._icon.gicon,stillArt);
}
assert.equal(weatherArtwork('weather-severe-alert'),null);
const fallback=new Sky();fallback._init();
setWeatherIllustration(fallback,'weather-clear',true);
assert.equal(fallback._icon.fallback_icon_name,'weather-clear');
fallback.play();
setWeatherIllustration(fallback,'weather-severe-alert',true);
assert.equal(fallback._icon.icon_name,'weather-severe-alert');
assert.equal(fallback.hasArtwork,false);
assert.equal(fallback.playing,false);
assert.equal(fallback._icon.transitions.length,0);

const zero=new Sky();zero._init();setWeatherIllustration(zero,'weather-showers',true);zero.play();assert.equal(new Set(zero._particles.children.map(d=>d.x)).size,6);zero.stop();
console.log('Nine weather variants, precipitation geometry, animation toggle, fallback, and lifecycle passed.');

assert.equal(weatherGradient('unknown', 100), weatherGradient('cloud', 100));
const transparent = weatherGradient('sun', 0);
assert.match(transparent, /background-gradient-start: rgba\(\d+, \d+, \d+, 0\.0000\)/);
assert.match(transparent, /background-gradient-end: rgba\(\d+, \d+, \d+, 0\.0000\)/);
assert.match(transparent, /box-shadow: none/);
assert.equal(weatherSurfaceTint('rain', 0)[3], 0);
assert.ok(weatherSurfaceTint('rain', 200)[3] > weatherSurfaceTint('rain', 100)[3]);
for (const intensity of [0, 50, 100, 150, 200]) {
    const style = weatherGradient('rain', intensity);
    assert.doesNotMatch(style, /padding|spacing|width|height|radius/);
    for (const match of style.matchAll(/rgba\((\d+), (\d+), (\d+), ([\d.]+)\)/g))
        assert.ok(Number(match[4]) >= 0 && Number(match[4]) <= 1);
}
