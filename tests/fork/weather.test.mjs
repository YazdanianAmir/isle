// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import * as astronomy from '../../gnome-extension/src/weatherAstronomy.js';

const extension = new URL('../../gnome-extension/', import.meta.url);
const raw = fs.readFileSync(new URL('src/pages/weather.js', extension), 'utf8');
const source = raw.replace(/^import .*;$/gm, '').replaceAll('export ', '');
const widgetSource = fs.readFileSync(new URL('src/weatherWidgets.js', extension), 'utf8');
// Provider timestamps are UTC instants; the host timezone must not affect the fixture.
let now=Date.UTC(2026,10,26,10);
class Clock extends Date{constructor(...args){super(...(args.length?args:[now]));}static now(){return now;}}
const base=Date.UTC(2026,10,26);
const civilUTC=d=>Date.UTC(d.getFullYear(),d.getMonth(),d.getDate());
const city={name:'Amsterdam',timezone:0,location:{has_coords:()=>true,get_coords:()=>[52.37,4.89],equal(other){return other===this;}}};
const other={name:'Tehran',timezone:4,location:{has_coords:()=>true,get_coords:()=>[35.69,51.39],equal(other){return other===this;}}};
const info={get_location:()=>({has_coords:()=>true,get_coords:()=>[44.43,26.1],get_timezone:()=>0,get_city_name:()=>'Bucharest',get_country_name:()=>'Romania',get_name:()=>'Airport station'})};
class Actor{get_children(){return this.children;}allocate(box){this.box=box;}has_style_class_name(n){return (this.classes??=[]).includes(n);}add_style_class_name(n){if(!this.has_style_class_name(n))this.classes.push(n);this['notify::style-class']?.();}remove_style_class_name(n){this.classes=(this.classes??=[]).filter(x=>x!==n);this['notify::style-class']?.();}get_preferred_width(){return [90,Math.max(160,(this.text?.length??0)*9)];}get_preferred_height(){return [32,34.3];}vfunc_get_preferred_height(){return [18.2,19.1];}set_height(h){this.height=h;}queue_repaint(){}constructor(props={}){this.layout_manager={};Object.assign(this,props);this.children=[];this.clutter_text={};}add_child(a){this.children.push(a);}remove_child(a){const i=this.children.indexOf(a);assert.ok(i>=0);this.children.splice(i,1);}insert_child_at_index(a,i){this.children.splice(i,0,a);}insert_child_above(a,b){this.children.splice(this.children.indexOf(b)+1,0,a);}set_child(a){this.child=a;}set_position(x,y){this.x=x;this.y=y;}set_size(w,h){this.width=w;this.height=h;}connect(n,fn){this[n]=fn;}destroy_all_children(){this.children=[];}set_style(s){this.style=s;}get_style(){return this.style;}hide(){this.visible=false;}show(){this.visible=true;}grab_key_focus(){}contains(a){return a===this||this.child?.contains?.(a)||this.children.some(c=>c.contains?.(a));}}
class Page extends Actor{_init(_daemon,props){Object.assign(this,props);this._pageHeight=props.height;this.active=false;this.mapped=true;}get pageHeight(){return this._pageHeight;}set pageHeight(height){if(this._pageHeight===height)return;this._pageHeight=height;this.onPageHeight(height);}emit(signal){this[signal]?.();}later(n,ms,fn){(this.timers??=new Map()).set(n,{at:now+ms,fn});}cancel(n){this.timers?.delete(n);}fire(n){const item=this.timers.get(n);assert.ok(item&&item.at<=now);this.timers.delete(n);item.fn();}}
Actor.prototype.connectObject = Actor.prototype.connect;
Object.defineProperty(Actor.prototype, 'visible', {
    get() { return this._visible; },
    set(value) {
        if (value !== this._visible) {
            this._visible = value;
            this['notify::visible']?.();
        }
    },
});
class ScrollView extends Actor {
    constructor(props) {
        super(props);
        this.vadjustment = new Actor({value:0,lower:0,upper:0,page_size:0,step_increment:0});
        this.vadjustment.connectObject = this.vadjustment.connect;
    }
}
class GridLayout {
    constructor(props) {
        Object.assign(this,props);
        this.cells = new Map();
    }
    attach(actor,column,row,width,height) {
        this.cells.set(`${column},${row}`,actor);
        this.container.add_child(actor);
    }
    get_child_at(column,row) {
        return this.cells.get(`${column},${row}`) ?? null;
    }
}
class Widget extends Actor {
    constructor(props) {
        super(props);
        if (this.layout_manager instanceof GridLayout)
            this.layout_manager.container = this;
    }
}
const Weather={};
const utcOffset = () => 0;
let systemOffsetAt = utcOffset;
function clockTime(t, zone=0) {
    const d = new Clock(t + zone * 3600000);
    const hour = d.getUTCHours();
    const minute = String(d.getUTCMinutes()).padStart(2, '0');
    return {to_timezone: z => clockTime(t, z), to_local: () => clockTime(t, systemOffsetAt(t)),
        get_utc_offset: () => zone * 3600e6,
        get_year: () => d.getUTCFullYear(), get_month: () => d.getUTCMonth()+1, get_day_of_month: () => d.getUTCDate(),
        format(fmt) {
            if (fmt === '%H:%M') return `${String(hour).padStart(2, '0')}:${minute}`;
            if (fmt === '%l:%M %p') return `${hour % 12 || 12}:${minute} ${hour < 12 ? 'AM' : 'PM'}`;
            return fmt.includes('%e') ? `Wednesday,  ${d.getUTCDate()} December` : d.toUTCString();
        }};
}
const Gio={BytesIcon:{new:bytes=>bytes}};
const Appearance={weatherArtwork:name=>name==='weather-clear-symbolic'?'<svg xmlns="http://www.w3.org/2000/svg"/>':null};
const GLib={getenv:()=>null,Bytes:class {constructor(data){this.data=data;}},DateTime:{new_from_unix_utc:t=>clockTime(t*1000),new_local:(y,m,d)=>clockTime(Date.UTC(y,m-1,d))}};
class Sky extends Actor {
    constructor(){super({playing:false,hasArtwork:true,_icon:new Actor({mapped:true})});this.starts=0;}
    stop(){this.playing=false;}
    play(){assert.equal(this._icon.mapped,true);assert.equal(this.playing,false);this.playing=true;this.starts++;}
}
class WeatherGraph extends Actor{constructor(){super();this._plot=new Actor();}setHours(hours){this.hours=hours;}}
let locationConnections=0,locationDisconnections=0;
const locationClient={info,connect(name,cb){assert.equal(name,'changed');this.changed=cb;locationConnections++;return 1;},disconnect(id){assert.equal(id,1);this.changed=null;locationDisconnections++;},update(){throw Error('No GNOME weather fetch allowed');}};
Weather.shellClient=()=>locationClient;Weather.Sky=Sky;Weather.skyOf=()=> 'sun';
Appearance.weatherGradient=(_sky,intensity)=> `background-color: rgba(18, 52, 86, ${intensity / 200});`;
Appearance.weatherSurfaceTint=(_sky,intensity)=>[0.3,0.4,0.5,intensity>0?0.2:0];
Appearance.setWeatherIllustration=(sky,icon,animate)=>{sky.icon=icon;sky.animatedArtwork=animate && animations;};
let tintLevel=0;
const Theme={solid:()=>[tintLevel,tintLevel,tintLevel],edge:()=>null};
const pending=[];let networkCalls=0;
class Session{send_and_read_async(message,p,token,callback){networkCalls++;pending.push({message,token,callback,session:this});}send_and_read_finish(result){return result;}abort(){this.aborted=true;}}
const Soup={Session,Message:{new:(method,url)=>({url,get_status:()=>200})}};
Gio.Cancellable=class {cancel(){this.cancelled=true;}};
const Cairo={LinearGradient:class {constructor(...args){assert.ok(args.every(Number.isFinite));this.coords=args;this.stops=[];}addColorStopRGBA(...args){assert.ok(args.every(Number.isFinite));this.stops.push(args);}}};
let cities=[city,other];const WorldClocks={shellSettings:()=>null,readCities:()=>cities};
let animations=true;const settings={get enable_animations(){return animations;},connect(n,cb){this.cb=cb;return 1;},disconnect(id){assert.equal(id,1);this.cb=null;}};
let timelineCount=0;class Timeline{constructor(props){Object.assign(this,props);timelineCount++;}connect(n,fn){assert.equal(n,'new-frame');this.frame=fn;}start(){this.running=true;}stop(){this.running=false;}}
const formatSource = fs.readFileSync(new URL('src/format.js', extension), 'utf8');
const Format = vm.runInNewContext(formatSource.replace(/^import .*;$/gm, '').replaceAll('export ', '') +
    '\n({timeOfDay, uses12Hour, setClockFormat})', {GLib, Gio});
Format.setClockFormat('24h');
const context={WorldClocks,Cairo,Soup,Theme,onUiScale:()=>{},GWeather:{TemperatureUnit:{DEFAULT:1,CENTIGRADE:3,FAHRENHEIT:4,KELVIN:2,to_real:()=>3}},Date:Clock,GLib,Gio,Appearance,TextEncoder,TextDecoder,Weather,Format,cityBounds:(d,z,referenceHour=13)=>[civilUTC(d)-z*3600000,civilUTC(d)-z*3600000+86400000,civilUTC(d)-z*3600000+referenceHour*3600000],GObject:{registerClass:c=>c},Page,WeatherGraph,St:{Settings:{get:()=>settings},DrawingArea:Actor,Widget:Actor,Bin:Actor,BoxLayout:Actor,Button:Actor,Icon:Actor,ScrollView:Actor,PolicyType:{NEVER:0,EXTERNAL:1,AUTOMATIC:2}},Clutter:{Timeline,LayoutManager:class{},ActorBox:{new:(x1,y1,x2,y2)=>({x1,y1,x2,y2})},EventType:{BUTTON_PRESS:1},KEY_Escape:65307,EVENT_PROPAGATE:false,EVENT_STOP:true,FixedLayout:Actor,BinLayout:Actor,BoxLayout:Actor,Orientation:{VERTICAL:1,HORIZONTAL:0},ActorAlign:{CENTER:1,END:2,START:3,FILL:4}},Pango:{EllipsizeMode:{NONE:0,END:1}},VERTICAL:{},cssLength:n=>`${n}px`,px:n=>n,label:(text,styleClass,props)=>new Actor({text,style_class:styleClass,...props}),iconButton:(_i,_s,fn)=>new Actor({click:fn})};
context.St.ScrollView = ScrollView;
context.St.Widget = Widget;
context.Clutter.GridLayout = GridLayout;
context.Pango.WrapMode = {WORD_CHAR:2};
context.Pango.Alignment = {RIGHT:2};
Object.assign(context.Clutter,{KEY_Up:65362,KEY_Down:65364,KEY_Page_Up:65365,KEY_Page_Down:65366,KEY_Home:65360,KEY_End:65367});
const bmsSource = fs.readFileSync(new URL('src/bms.js', extension), 'utf8');
Object.assign(context, vm.runInNewContext(
    bmsSource.replace(/^import .*;$/gm, '').replaceAll('export ', '') +
        '\n({popupBlurActive, popupBlurTarget, setPopupBlurRadius})',
    {...context, displayScale: () => 1}));
const expandedSource = fs.readFileSync(new URL('src/expanded.js',extension),'utf8');
const {ExpandedView, PAGE_HEIGHT, LARGE_PAGE_HEIGHT, EXPANDED_WIDTH, LARGE_WIDTH} = vm.runInNewContext(
    expandedSource.replace(/^import .*;$/gm,'').replaceAll('export ','') +
        '\n({ExpandedView, PAGE_HEIGHT, LARGE_PAGE_HEIGHT, EXPANDED_WIDTH, LARGE_WIDTH})',
    {...context, GObject:{registerClass:(_meta,klass)=>klass}, displayScale:()=>1, uiScale:()=>1,
        slideBy:(actor,_axis,_from,to)=>{actor.translation_x=to;},
        Clutter:{...context.Clutter,AnimationMode:{EASE_OUT_CUBIC:1}}});

const graphSource = fs.readFileSync(new URL('src/weatherGraph.js', extension), 'utf8');
const graphHelpers = vm.runInNewContext(
    graphSource.replace(/^import .*;$/gm, '').replaceAll('export ', '') +
        '\n({ForecastMarkerLayout, forecastMarker, emptyForecastMarkers})',
    {...context});
Object.assign(context, graphHelpers, {PAGE_HEIGHT, LARGE_PAGE_HEIGHT});
const names=widgetSource.match(/export \{ ([^}]+) \};/)[1];
let widgetScale = 1;
const widgets=vm.runInNewContext(widgetSource.replace(/^import .*;$/gm,'').replace(/export \{[^}]+\};/,'')+'\n({'+names+'})',
    {...context, SUN_HORIZON: astronomy.SUN_HORIZON, px: n => n * widgetScale});
const imported=raw.match(/import \{([^}]+)\} from '\.\.\/weatherWidgets\.js';/)[1].split(',').map(s=>s.trim());
for(const name of imported){assert.ok(Object.hasOwn(widgets,name),name);context[name]=widgets[name];}
const astronomyImports = raw.match(/import \{([^}]+)\} from '\.\.\/weatherAstronomy\.js';/)[1];
for (const name of astronomyImports.split(',').map(value => value.trim())) {
    assert.equal(typeof astronomy[name], 'function', name);
    context[name] = astronomy[name];
}
const {cardWidths,DetailRowLayout}=widgets;
const {forecastDays,WeatherPage,condition,displayTemp,parseWeather,parseSupplement,SupplementCache,supplementURL,windBearing,modelSample,tempText,civilKey:dateKey,pickerStyle,metricSeries,metricAnnotations,rollingHours,pollenPeaks,recentPollen,weatherUpdateText}=vm.runInNewContext(source+'\n({forecastDays,WeatherPage,condition,displayTemp,parseWeather,parseSupplement,SupplementCache,supplementURL,windBearing,modelSample,tempText,civilKey,pickerStyle,metricSeries,metricAnnotations,rollingHours,pollenPeaks,recentPollen,weatherUpdateText})',context);
// A standalone page gets the same height assignment the upstream pager makes.
function syncTestPageHeight(page, large = page.has_style_class_name('isle-large')) {
    if (large)
        page.add_style_class_name('isle-large');
    else
        page.remove_style_class_name('isle-large');
    page.pageHeight = (large ? LARGE_PAGE_HEIGHT : PAGE_HEIGHT) + page.extraHeight;
}

const forecastButton = entry => entry.forecastButton ?? entry;
const local={name:'Bucharest',timezone:0,location:info.get_location()};
const hourlyTimes=Array.from({length:168},(_,i)=>base/1000+i*3600);
const arr=v=>hourlyTimes.map((_,i)=>typeof v==='function'?v(i):v);
const fixture={utc_offset_seconds:0,hourly:{time:hourlyTimes,temperature_2m:arr(i=>-4+i%24/2),apparent_temperature:arr(-6),relative_humidity_2m:arr(80),weather_code:arr(i=>i%24<7?0:2),is_day:arr(i=>i%24>=7&&i%24<18?1:0),wind_speed_10m:arr(10),wind_direction_10m:arr(45),pressure_msl:arr(1022),dew_point_2m:arr(-3.6),visibility:arr(10000),wind_gusts_10m:arr(22),precipitation_probability:arr(20),precipitation:arr(.4),uv_index:arr(1.5)},current:{time:now/1000,temperature_2m:3,apparent_temperature:-1,relative_humidity_2m:75,weather_code:0,is_day:1,wind_speed_10m:14.8,wind_direction_10m:45,pressure_msl:1021},daily:{time:Array.from({length:7},(_,i)=>base/1000+i*86400),precipitation_sum:[9.6,0,null,-1,6,0,0],temperature_2m_max:Array(7).fill(8),temperature_2m_min:Array(7).fill(-4),weather_code:Array(7).fill(2),sunrise:Array.from({length:7},(_,i)=>base/1000+i*86400+7*3600),sunset:Array.from({length:7},(_,i)=>base/1000+i*86400+17*3600)}};
const state=parseWeather(fixture);
assert.equal(state.rows.length,168);assert.equal(state.current.temperature_2m,3);assert.equal(state.current.dew_point_2m,-3.6);assert.equal(state.current.visibility,10000);
assert.equal(state.daily['2026-11-26'].sunrise,base+7*3600000);
assert.deepEqual(Object.values(state.daily).slice(0,4).map(day=>day.precipitation_sum),[9.6,0,null,null]);
assert.match(supplementURL('44.43,26.10','weather'),/daily=[^&]*precipitation_sum/);
assert.equal(weatherUpdateText(state,now,false,'Unavailable'),'Unavailable');
assert.equal(weatherUpdateText({...state,fetched:now-120000},now,false,'Unavailable'),'Updated 2 min ago');
assert.equal(weatherUpdateText({...state,fetched:now-7200000,stale:true},now,false,'Unavailable'),'Cached · updated 2 h ago');
assert.equal(weatherUpdateText({...state,fetched:now-7200000,stale:true},now,true,'Unavailable'),'Refreshing · updated 2 h ago');
const peaks = pollenPeaks([{grass_pollen:50,birch_pollen:0,alder_pollen:8,mugwort_pollen:10}]);
assert.deepEqual(Array.from(peaks,({value,level})=>[value,level]),[[8,0],[0,null],[50,2],[10,1],[null,null],[null,null]]);
const day = 86400000;
const recent = recentPollen({
    rows:[{time:base-8*day,alder_pollen:15},{time:base-1000,grass_pollen:1},{time:base,birch_pollen:40}],
    recentPollen:{grass_pollen:base-2*day,olive_pollen:base-3*day,ragweed_pollen:base-8*day},
},new Clock(2026,10,26),local.timezone);
assert.deepEqual(Object.entries(recent).sort(),[['grass_pollen',base-1000],['olive_pollen',base-3*day]]);
// Simulate an API response for UTC+02:00 and UTC-05:00 independently of the host.
for(const offset of [7200,-18000,12600]){
    const shifted=structuredClone(fixture);shifted.utc_offset_seconds=offset;
    for(const field of ['time','sunrise','sunset'])shifted.daily[field]=shifted.daily[field].map(t=>t-offset);
    const result=parseWeather(shifted);
    assert.equal(result.daily['2026-11-26'].sunrise,base+7*3600000-offset*1000);
    assert.equal(Object.keys(result.daily).length,7);
    assert.equal(result.daily['2026-12-02'].sunset,base+6*86400000+17*3600000-offset*1000);
}
const days=forecastDays(state,local);assert.equal(days.length,7);assert.equal(days[0].day.temp,3);assert.equal(days[0].day.high,8);assert.equal(days[0].day.low,-4);assert.equal(days[0].day.hours.length,24);assert.equal(days[1].day.hours.length,24);assert.equal(days[0].day.icon,'weather-clear-symbolic');assert.equal(days[0].icon,'weather-few-clouds-symbolic');assert.equal(days[1].day.hours[0].icon,'weather-clear-night-symbolic');
assert.equal(forecastDays(state,local,new Clock(),4)[0].day.temp,37);assert.equal(displayTemp(0,4),32);assert.equal(tempText(-3.6,3),'-3.6°C');assert.equal(tempText(null),null);assert.equal(condition(95).icon,'weather-storm-symbolic');assert.equal(condition(77).icon,'weather-snow-symbolic');assert.equal(condition(48).icon,'weather-fog-symbolic');assert.equal(condition(null).summary,'Conditions unavailable');assert.equal(windBearing({wind_direction_10m:359}).name,'N');
const bad=structuredClone(fixture);bad.hourly.dew_point_2m[10]=-573.3;bad.hourly.visibility[10]=-1;bad.hourly.temperature_2m[10]=null;bad.hourly.precipitation[10]=0;const parsed=parseWeather(bad);assert.equal(parsed.rows[10].dew_point_2m,null);assert.equal(parsed.rows[10].temperature_2m,null);assert.equal(parsed.rows[10].precipitation,0);assert.equal(parsed.current.visibility,null);
assert.throws(()=>parseWeather({hourly:{time:[base/1000],temperature_2m:[null]}}));
const remote=forecastDays(state,other,new Clock(base+23*3600000));assert.equal(remote[0].date.getDate(),27);assert.equal(remote[0].day.hours.length,24);assert.equal(remote[0].day.hours[0].time,base+20*3600000);
// Today's graph retains every sample in the city-local day, even at 23:30.
const lateToday=forecastDays(state,local,new Clock(base+23.5*3600000))[0];
assert.equal(lateToday.day.hours.length,24);assert.equal(lateToday.day.hours[0].time,base);assert.equal(lateToday.day.hours.at(-1).time,base+23*3600000);
const rainyMidnight = structuredClone(state);
rainyMidnight.rows[24].precipitation_probability = 0;
const justBeforeMidnight = new Clock(base + 23.5 * 3600000);
assert.deepEqual({...forecastDays(rainyMidnight,local,justBeforeMidnight,3,{overview:true})[0].day.rain},
    {chance:0,period:'23:00–00:00'});
const atMidnight = new Clock(base + 86400000);
assert.deepEqual({...forecastDays(rainyMidnight,local,atMidnight,3,{overview:true})[0].day.rain},
    {chance:20,period:'00:00–01:00'});
rainyMidnight.rows[24].precipitation_probability = null;
assert.equal(forecastDays(rainyMidnight,local,justBeforeMidnight,3,{overview:true})[0].day.rain,undefined);
const selectedToday=state.rows.filter(r=>r.time>=base&&r.time<base+86400000);
for(const field of ['temperature_2m','wind_speed_10m','relative_humidity_2m','precipitation_probability'])
    assert.equal(metricSeries(selectedToday,field).rows.length,24,field);
for(const [field,unit] of [['wind_speed_10m','km/h'],['relative_humidity_2m','%'],['precipitation_probability','%']]){
    const strip=metricAnnotations(metricSeries(selectedToday,field),field,unit,local);
    assert.ok(strip.layout_manager instanceof graphHelpers.ForecastMarkerLayout);
    const markers=strip.get_children();
    assert.ok(markers.length>0);assert.ok(markers.every(cell=>cell.children.length===3&&cell.style_class==='isle-weather-graph-marker'));
    assert.ok(markers.every(cell=>cell.children[1].style_class==='isle-weather-graph-icon-slot'));
}
const emptyMarkers=metricAnnotations(metricSeries([],'wind_speed_10m'),'wind_speed_10m','km/h',local);
const [referenceMarker,emptyCell]=emptyMarkers.get_children();
assert.equal(referenceMarker.opacity,0);
assert.equal(emptyCell.text,'Forecast unavailable');
emptyMarkers.layout_manager.vfunc_allocate(emptyMarkers,{x1:2,y1:3,get_width:()=>300,get_height:()=>44});
assert.ok(emptyCell.box.x1>=2&&emptyCell.box.x2<=302&&emptyCell.box.y1>=3&&emptyCell.box.y2<=47);
assert.doesNotMatch(raw,/weather\.filter\(r=>r\.time>=now\)/);
const nearMidnight=base+23.5*3600000;
const upcoming=rollingHours(state.rows,local,nearMidnight,3);
assert.equal(upcoming.length,10);
assert.equal(upcoming[0].time,base+86400000);
assert.equal(upcoming.at(-1).time,base+33*3600000);
// Keep provider extrema and samples independent, even when the rolling graph
// crosses midnight in a city whose date differs from UTC.
const singapore = {...other, name:'Singapore', timezone:8};
const singaporeResponse = structuredClone(fixture);
singaporeResponse.utc_offset_seconds = 8 * 3600;
singaporeResponse.hourly.time = singaporeResponse.hourly.time.map(t => t - 8 * 3600);
singaporeResponse.daily.time = singaporeResponse.daily.time.map(t => t - 8 * 3600);
singaporeResponse.hourly.temperature_2m[23] = 30.6;
singaporeResponse.hourly.temperature_2m[24] = 32.1;
singaporeResponse.daily.temperature_2m_max[0] = 30.4;
const singaporeState = parseWeather(singaporeResponse);
const singaporeLate = base + 15 * 3600000;
const singaporeDays = forecastDays(singaporeState,singapore,new Clock(singaporeLate),3);
const singaporeRolling = rollingHours(singaporeState.rows,singapore,singaporeLate,3);
assert.equal(singaporeDays[0].day.high,30);
assert.equal(singaporeDays[0].day.hours.at(-1).temp,31);
assert.equal(singaporeDays[0].day.hours.at(-1).time,singaporeLate);
assert.equal(singaporeDays[1].day.hours[0].time,singaporeLate + 3600000);
assert.deepEqual(Array.from(singaporeRolling.slice(0,2), hour => hour.temp),[31,32]);
const u=new URL(supplementURL('44.43,26.10','weather'));assert.equal(u.searchParams.get('forecast_days'),'7');for(const f of ['temperature_2m','weather_code','pressure_msl','dew_point_2m','visibility'])assert.ok(u.searchParams.get('hourly').split(',').includes(f));assert.match(u.searchParams.get('daily'),/sunrise,sunset/);assert.match(u.searchParams.get('current'),/temperature_2m/);
assert.match(supplementURL('44.43,26.10','air'),/grass_pollen/);assert.doesNotMatch(supplementURL('35.69,51.39','air'),/pollen/);
console.log('PASS: normalized forecast, daily extrema, current fallback, WMO icons, units, city-local time, 7 days, missing/invalid values and batched queries.');
function respond(req,json,status=200){const bytes=new TextEncoder().encode(JSON.stringify(json));req.message.get_status=()=>status;req.callback(req.session,{get_size:()=>bytes.length,get_data:()=>bytes});}
const page=new WeatherPage();
const island = new Actor({popupBlurred: false});
let animateSky=true;
let intensity=100;
const savedBooleans = {'local-atmosphere':false, 'local-graph':false};
const settingSignals = new Map();
page._init(null,{
    get_boolean(key) {
        return key==='local-weather-animation' ? animateSky : savedBooleans[key];
    },
    get_int(key) {
        assert.equal(key,'local-intensity');
        return intensity;
    },
    connect(signal, callback) {
        settingSignals.set(signal,callback);
        return signal;
    },
    disconnect(signal) {
        assert.ok(settingSignals.delete(signal));
    },
},{height:PAGE_HEIGHT},island);
assert.deepEqual([...settingSignals.keys()],['changed::local-intensity','changed::local-weather-animation']);
page.connect('extra-height-changed',()=>syncTestPageHeight(page));
const schema = fs.readFileSync(new URL('schemas/org.gnome.shell.extensions.isle.gschema.xml', extension), 'utf8');
const prefs = fs.readFileSync(new URL('prefs.js', extension), 'utf8');
for (const key of ['local-atmosphere','local-graph','local-city']) {
    assert.ok(!schema.includes(`name="${key}"`));
    assert.ok(!prefs.includes(key));
}
page.active=true;
page.onActivate();
assert.equal(page.pageHeight,PAGE_HEIGHT);
assert.equal(page.preferredWidth,null);
assert.equal(page._dashboardToggle.accessible_name,'Expand dashboard');
assert.equal(networkCalls,2);
assert.equal(page._message.text,'Loading forecast…');
assert.equal(page._skeleton,undefined);
const initialSession = page._supplement.session;
const initialPending = [...page._supplement.pending];
const initialTimers = [...page.timers];
page._dashboardToggle.clicked();
assert.equal(page.pageHeight,580);
assert.equal(page.preferredWidth,720);
assert.equal(page._dashboardToggle.label,'Collapse dashboard');
assert.equal(networkCalls,2);
assert.equal(page._supplement.session,initialSession);
assert.deepEqual([...page._supplement.pending],initialPending);
assert.deepEqual([...page.timers],initialTimers);
assert.equal(page._message.visible,false);
assert.equal(page._skeleton.visible,true);
assert.equal(page._scroll.visible,false);
{
    for (const [preset, height] of [[580,51],[620,59]]) {
        syncTestPageHeight(page,preset===620);
        assert.equal(page._weatherGraph._plot.style, `height: ${height + 2}px; min-height: 36px;`);
        assert.equal(page._weatherGraph.style, 'spacing: 0px;');
        assert.ok(page._skeletonPlot.style.startsWith(`height: ${height + 2}px;`));
    }
    assert.equal(page._scroll.vscrollbar_policy, context.St.PolicyType.AUTOMATIC);
}
const firstPulse=page._pulse.timeline;assert.ok(firstPulse.running);assert.ok(page._skeletonBars.length>30);
firstPulse.frame(firstPulse,0);const initial=page._skeletonBars[0].opacity;firstPulse.frame(firstPulse,800);assert.ok(page._skeletonBars[0].opacity>initial);
assert.equal(page._cityName.opacity,undefined); // text is not animated
const previousCount=timelineCount;page._sync();assert.equal(timelineCount,previousCount);
animations=false;page._syncLoadingPulse();assert.equal(page._pulse.timeline,null);assert.ok(page._skeletonBars.every(b=>b.opacity===255));animations=true;page._syncLoadingPulse();assert.ok(page._pulse.timeline.running);
page.mapped=false;page._syncLoadingPulse();assert.equal(page._pulse.timeline,null);page.mapped=true;page._syncLoadingPulse();assert.ok(page._pulse.timeline.running);
function scrollDashboard(view,value) {
    const adjustment = view.vadjustment;
    adjustment.value = value;
    adjustment['notify::value'](adjustment);
}
page._citySelector.clicked();
assert.equal(page._picker.visible,true);
scrollDashboard(page._skeleton,20);
assert.equal(page._picker.visible,false);
page._citySelector.clicked();
assert.equal(page._picker.visible,true);
const [weatherReq,airReq]=pending.slice(-2);respond(weatherReq,fixture);assert.equal(firstPulse.running,false);assert.ok(page._pulse.bars.includes(page._aqiBar));assert.equal(page._skeleton.visible,false);assert.equal(page._scroll.visible,true);assert.match(page._pollenButton.accessible_name,/Loading pollen forecast/);assert.equal(page._strip.children.length,7);assert.equal(page._cityCredit.text,'Data: Open-Meteo · CAMS ENSEMBLE');assert.equal(page._weatherBig.text,'3°');assert.equal(page._sky.icon,'weather-clear-symbolic');assert.equal(page._weatherGraph.hours.length,24);assert.ok(page._weatherDetails.children.length>0);assert.equal(locationConnections,1);assert.equal(page._weatherGraph._plot.style,'height: 61px; min-height: 36px;');assert.equal(page._sidebar.width,220);assert.equal(page._selectorLabel.text,'Bucharest');assert.equal(page._cityCountry.text,'Romania');
assert.equal(page._picker.visible,false);
assert.equal(page._cityName.text,'Updated just now');
assert.equal(page._cityBarHost,page._weatherView);
assert.equal(page._citySelectorHost,page._cityIdentity);
const gridRows = surface => surface.children[0].children;
const gridCells = surface => gridRows(surface).flatMap(row=>row.children[0].children);
const metricCells = card => gridCells(card.children[1]);
const cellValues = cell => cell.children[1].children[1].children;
const cellValue = cell => cellValues(cell)[0].text;
assert.equal(cellValue(metricCells(page._detailsHost.children[0])[1]),'1021 hPa');
const dailyCells = weather => gridCells(weather._dailyConditions.grid.children[0]);
assert.equal(cellValue(dailyCells(page)[2]),'9.6 mm');
assert.deepEqual(page._weatherDetails.children.map(cell=>cell.children.at(-1).text),['-1°','14.8 km/h NE','75%','20%']);
assert.equal(page._weatherDetails.children[3].accessible_name,'Hourly rain chance 20% · 10:00–11:00');
respond(airReq,{hourly:{time:[base/1000+10*3600],european_aqi:[42],grass_pollen:[22],birch_pollen:[0]}});
assert.match(page._pollenButton.accessible_name,/Pollen · Moderate/);
assert.deepEqual(cellValues(dailyCells(page)[3]).map(actor=>actor.text),['42','Moderate']);
const dailyBeforePollen = page._supplementTile.children.slice();
const beforePollenTimers = [...page.timers];
Object.assign(page._content,{width:720,height:520,transform_stage_point:(x,y)=>[true,x,y]});
Object.assign(page._citySelector,{width:150,height:24,get_transformed_position:()=>[16,70-page._scroll.vadjustment.value]});
page._citySelector.clicked();
const previousCityList = page._pickerList;
assert.equal(page._pickerFrame.y,98);
scrollDashboard(page._scroll,22);
assert.equal(page._picker.visible,false);
page._citySelector.clicked();
assert.equal(page._pickerList,previousCityList);
assert.equal(page._pickerFrame.y,76);
page._citySelector.clicked();
scrollDashboard(page._scroll,0);
page._picker.get_theme_node = () => ({get_horizontal_padding:()=>12,get_vertical_padding:()=>12});
page._pollenButton.clicked();
assert.equal(page._picker.visible,true);
const [pollenContent] = page._picker.children;
assert.ok(!(pollenContent instanceof ScrollView));
const [, pollenDate, pollenGrid, historyRule, historyTitle, historySummary] = pollenContent.children;
assert.match(pollenDate.text,/Daily peaks/);
assert.equal(pollenDate.clutter_text.ellipsize,context.Pango.EllipsizeMode.NONE);
const pollenCell = (column,row) => pollenGrid.layout_manager.get_child_at(column,row);
const pollenRow = row => [0,1,2].map(column=>pollenCell(column,row)?.text ?? null);
assert.deepEqual(pollenRow(0),['Alder','Unavailable',null]);
assert.deepEqual(pollenRow(1),['Birch','0 grains/m³',null]);
assert.deepEqual(pollenRow(2),['Grass','22 grains/m³','Moderate']);
assert.equal(pollenCell(1,1).x_align,context.Clutter.ActorAlign.END);
assert.equal(pollenCell(2,2).x_align,context.Clutter.ActorAlign.START);
assert.match(historyRule.style,/height: 1px/);
assert.equal(historyTitle.text,'Cached forecasts · 7 days before today');
assert.equal(historySummary.text,'No previous pollen activity cached');
assert.equal(page._pollenButton['key-press-event'](page._pollenButton,{get_key_symbol:()=>context.Clutter.KEY_Escape}),context.Clutter.EVENT_STOP);
assert.equal(page._picker.visible,false);
{
    // Simulate an elevated text scale with content taller than the allocated viewport.
    const picker = page._picker;
    picker.get_preferred_height = () => {
        const height = picker.children[0] instanceof ScrollView ? picker.children[0].height + 12 : 620;
        return [height,height];
    };
    Object.assign(page._pollenButton,{width:90,height:28,get_transformed_position:()=>[390,400]});
    page._pollenButton.clicked();
    const [viewport] = picker.children;
    assert.ok(viewport instanceof ScrollView);
    assert.equal(viewport.height,508);
    assert.equal(page._pickerFrame.y,0);
    assert.equal(viewport.child.children.at(-2).text,historyTitle.text);
    assert.equal(viewport.can_focus,true);
    const adjustment = viewport.vadjustment;
    Object.assign(adjustment,{upper:608,page_size:508,step_increment:16});
    const keyPress = key => viewport['key-press-event'](viewport,{get_key_symbol:()=>key});
    assert.equal(keyPress(context.Clutter.KEY_End),context.Clutter.EVENT_STOP);
    assert.equal(adjustment.value,100);
    assert.equal(keyPress(context.Clutter.KEY_Home),context.Clutter.EVENT_STOP);
    assert.equal(adjustment.value,0);
    assert.equal(keyPress(context.Clutter.KEY_Escape),context.Clutter.EVENT_PROPAGATE);
    assert.equal(picker['key-press-event'](picker,{get_key_symbol:()=>context.Clutter.KEY_Escape}),context.Clutter.EVENT_STOP);
    assert.equal(picker.visible,false);
    delete picker.get_preferred_height;
}
assert.deepEqual(page._supplementTile.children,dailyBeforePollen);
page._citySelector.clicked();
assert.ok(page._picker.children.includes(page._pickerList));
assert.notEqual(page._pickerList,previousCityList);
page._citySelector.clicked();
assert.deepEqual([...page.timers],beforePollenTimers);
assert.equal(networkCalls,2);
{
    const getLocation = info.get_location;
    const time = page._cityTimeLabel;
    assert.equal(time.visible,false);
    assert.equal(time.text,'');
    systemOffsetAt = () => 1;
    page._sync();
    assert.equal(time.visible,true);
    assert.equal(time.text,'10:00');
    info.get_location = () => ({...getLocation(), get_timezone: () => null});
    GLib.TimeZone = {new_local: () => 0};
    page._sync();
    assert.equal(time.visible,false);
    assert.equal(page._scroll.visible,true);
    info.get_location = getLocation;
    page._sync();
    assert.equal(time.visible,true);
    systemOffsetAt = utcOffset;
    page._sync();
    assert.equal(time.visible,false);
    assert.equal(networkCalls,2);
}
assert.equal(page._sidebar.children[1],page._strip);
assert.equal(page._airCredit,undefined);
assert.equal(page._cityCredit.text,'Data: Open-Meteo · CAMS ENSEMBLE');
assert.ok(!page._supplementTile.children.some(c=>c.text?.includes('CAMS')));
assert.match(pickerStyle(),/rgb\(17,17,17\)/);
{
    const originalStyle = page._picker.get_style();
    page._picker.show();
    tintLevel = 0.1;
    page.syncTheme();
    assert.match(page._picker.get_style(),/background-color: rgb\(42,42,42\)/);
    assert.equal(page._picker.visible,true);
    assert.equal(page._pickerBlur.visible,false);

    island.popupBlurred = true;
    island['popup-blur-changed']();
    assert.equal(page._pickerBlur.visible,true);
    assert.equal(page._pickerBlur.get_style(),'border-radius: 11.00px;');
    assert.match(page._picker.get_style(),/background-color: rgb\(42,42,42\)/);
    page._pickerBlur.add_style_class_name('bms-popup-blurred');
    assert.match(page._picker.get_style(),/background-color: rgba\(42,42,42,0\.98\)/);
    page._pickerBlur.remove_style_class_name('bms-popup-blurred');
    assert.match(page._picker.get_style(),/background-color: rgb\(42,42,42\)/);
    page._pickerBlur.add_style_class_name('bms-popup-blurred');
    island.popupBlurred = false;
    island['popup-blur-changed']();
    assert.equal(page._pickerBlur.visible,false);
    assert.match(page._picker.get_style(),/background-color: rgb\(42,42,42\)/);

    island.popupBlurred = true;
    island['popup-blur-changed']();
    page._closePicker();
    assert.equal(page._picker.visible,false);
    assert.equal(page._pickerLayer.visible,false);
    assert.equal(page._pickerBlur.visible,false);
    page._pickerBlur.remove_style_class_name('bms-popup-blurred');
    island.popupBlurred = false;
    tintLevel = 0;
    page.syncTheme();
    assert.equal(page._picker.get_style(),originalStyle);
}
assert.deepEqual(page._scroll.child.children,[page._body]);
assert.deepEqual(page._body.children,[page._main,page._sidebar]);
assert.deepEqual(page._main.children,[page._weatherView,page._detailPair]);
assert.deepEqual(page._detailPair.children,[page._detailLeft,page._astroHost]);
assert.deepEqual(page._detailLeft.children,[page._detailsHost,page._supplementTile]);
assert.equal(page._detailLeft.style,'spacing: 5px;');
assert.equal(page._supplementTile.y_expand,true);
assert.equal(page._weatherTop.y_expand,false);
assert.ok([page._body,page._weatherView,page._weatherGraph,page._weatherGraph._plot,
    page._detailPair,page._astroHost,page._sidebar,page._strip,...page._strip.children].every(actor => actor.y_expand));
assert.equal(page._detailsHost.y_expand,true);
assert.ok(page._detailsHost.children[0].children.slice(1).every(row => row.y_expand));
assert.ok(page._astroHost.children.every(card => card.y_expand && card.children[1].y_expand));
function sunActors(weather) {
    const card = weather._astroHost.children[0];
    const [title, daylight] = card.children[0].children;
    const [,plot,times] = card.children;
    const [,status] = times.children;
    return {card, title, status, times, plot, daylight};
}
assert.match(sunActors(page).title.text,/^Sun/);
function moonActors(weather) {
    const card = weather._astroHost.children[1];
    const [title, status] = card.children[0].children;
    const [,plot,times,phaseRow] = card.children;
    const [disk, readings] = phaseRow.children;
    const [illumination, phase] = readings.children;
    return {card, title, status, times, plot, disk, illumination, phase};
}
assert.match(moonActors(page).title.text,/^Moon/);
{
    const samples = [-91, -25, -8, 0, 8, 25, 60, 91];
    const [card] = widgets.astronomyTiles({solar:{samples}, phase:{fraction:.5, name:'First quarter'}, daylightText:'9h 13m daylight'});
    const [placeholder] = widgets.astronomyTiles({}, widgets.skeletonBar);
    const [,plot] = card.children;
    assert.equal(plot.style,'min-width: 44px; height: 72px; min-height: 54px;');
    assert.match(placeholder.children[1].style,/height: 72px; min-height: 54px/);
    assert.equal(plot.y_align,context.Clutter.ActorAlign.FILL);
    assert.equal(placeholder.children[1].y_align,plot.y_align);
    for (const element of [card,placeholder]) {
        assert.equal(element.children.length,3);
        assert.ok(element.children[1].x_expand && element.children[1].y_expand);
        assert.equal(element.children[2].children.length,3);
        assert.equal(element.children[2].children[0].x_expand,true);
    }

    const repaint = (plot,width,height,position) => {
        const points = [], arcs = [], gradients = [], arcColors = [];
        let color;
        const pathPoint = (x,y) => points.push([x,y]);
        plot.get_surface_size = () => [width,height];
        plot.get_context = () => ({
            setLineCap(){}, setLineJoin(){}, setSourceRGBA(...rgba){color = rgba;}, setLineWidth(){},
            moveTo:pathPoint, lineTo:pathPoint, stroke(){}, strokePreserve(){},
            setSource: gradient => gradients.push(gradient),
            arc(x,y,radius) {
                arcs.push([x,y,radius]);
                arcColors.push(color);
            },
            fill(){}, $dispose(){},
        });
        plot.trajectoryPosition = position;
        plot.repaint(plot);
        return {points,arcs,gradients,arcColors};
    };
    try {
        for (const [scale,allocatedHeight] of [[1,36],[1,55],[2,60]]) {
            widgetScale = scale;
            const width = 96 * scale, height = allocatedHeight * scale;
            const horizon = height / 2;
            const {points,arcs,gradients} = repaint(plot,width,height,{progress:1, elevation:91, isDay:true});
            const [guide,ink] = gradients;
            assert.equal(guide.stops[0][4],0);
            assert.ok(guide.stops[1][4] > 0);
            assert.equal(guide.stops.at(-1)[4],0);
            assert.deepEqual(guide.coords,[6*scale,0,width-6*scale,0]);
            assert.deepEqual(ink.stops[2],[3/7,1,.78,.42,1]);
            assert.equal(points[0][1],horizon);
            const curve = points.slice(2);
            const elevations = curve.map(([,y]) => y);
            assert.ok(elevations.every((y,i) => i === 0 || y < elevations[i-1]));
            assert.equal(elevations[3],horizon);
            const peak = (horizon-elevations[5])/scale;
            assert.ok(peak > (allocatedHeight === 36 ? 5 : 9));
            const top = 5.8*scale;
            assert.ok(Math.abs(elevations.at(-1)-top) < 1e-9);
            const [x,y,radius] = arcs[0];
            assert.deepEqual([x,y],curve.at(-1));
            assert.ok(x+radius < width && y-radius >= -1e-9);
            assert.ok(curve[0][0]-radius > 0 && curve[0][1]+radius <= height+1e-9);
        }
    } finally {
        widgetScale = 1;
    }

    const nightPlot = widgets.astronomyTiles({solar:{samples:[-8,8,8,-8,-25]},
        phase:{fraction:.5, name:'First quarter'}, daylightText:'9h 13m daylight'})[0].children[1];
    for (const [progress,elevation,start] of [[.0625,-4,0],[.875,-16,.625]]) {
        const {gradients,arcColors} = repaint(nightPlot,96,44,{progress,elevation,isDay:false});
        const active = gradients[1].stops.filter(stop=>stop[4]===1);
        assert.equal(active[0][0],start);
        assert.equal(active.at(-1)[0],progress);
        const [outerGlow, innerGlow, marker, glint] = arcColors;
        const rgba = active.at(-1).slice(1);
        const rgb = rgba.slice(0,3);
        assert.deepEqual(outerGlow,[...rgb,.24]);
        assert.deepEqual(innerGlow,[...rgb,.38]);
        assert.deepEqual(marker,rgba);
        assert.deepEqual(glint,[1,1,1,.95]);
        assert.notDeepEqual(active[0].slice(1),active.at(-1).slice(1));
    }
    for (const [geometric, expected] of [
        [-25,[.57,.74,1]],[-18,[.57,.74,1]],[-15,[.61,.54,.86]],
        [-9,[.77,.54,.75]],[(-6+astronomy.SUN_HORIZON)/2,[1,.62,.37]],
        [astronomy.SUN_HORIZON,[1,.78,.42]],[12,[1,.78,.42]],
    ]) {
        const elevation = geometric-astronomy.SUN_HORIZON;
        const {arcColors} = repaint(nightPlot,96,72,{progress:.5,elevation,isDay:elevation>=0});
        const marker = arcColors[2];
        assert.ok(expected.every((channel,i)=>Math.abs(channel-marker[i])<1e-9));
        assert.equal(marker[3],1);
    }
    for (const boundary of [-18,-12,-6,astronomy.SUN_HORIZON]) {
        const colorsAt = [-.001,.001].map(offset=>{
            const elevation = boundary+offset-astronomy.SUN_HORIZON;
            return repaint(nightPlot,96,72,{progress:.5,elevation,isDay:elevation>=0}).arcColors[2];
        });
        assert.ok(colorsAt[0].every((channel,i)=>Math.abs(channel-colorsAt[1][i])<.001));
    }
    const future = repaint(nightPlot,96,44,null);
    assert.equal(future.gradients.length,1);
    assert.equal(future.arcs.length,0);
    assert.equal(future.points.length,7);

    const moonCard = widgets.astronomyTiles({lunar:{samples:[8,-8,-8,8,25]},
        phase:{fraction:.5, name:'First quarter'}})[1];
    const {plot: moonPlot, status, phase, illumination} = moonActors({_astroHost:{children:[null,moonCard]}});
    assert.equal(moonPlot.y_align,context.Clutter.ActorAlign.FILL);
    for (const reading of [status, phase, illumination])
        assert.equal(reading.clutter_text.ellipsize,context.Pango.EllipsizeMode.NONE);
    moonCard.setLunarPhase({fraction:.25, name:'Waning crescent', waxing:false});
    assert.equal(illumination.text,'25.0% illuminated');
    assert.equal(phase.text,'Waning crescent');
    for (const [progress,elevation,start,aboveHorizon,color] of [
        [0.0625, 4, 0, true, [.80,.88,1]],
        [0.5, -8, .125, false, [.52,.67,.90]],
        [0.875, 16, .625, true, [.80,.88,1]],
    ]) {
        moonCard.setLunarPosition({progress,elevation,aboveHorizon});
        assert.equal(status.text,aboveHorizon ? 'Above horizon' : 'Below horizon');
        const {points,arcs,gradients} = repaint(moonPlot,96,56,moonPlot.trajectoryPosition);
        assert.deepEqual(gradients[1].stops.slice(2,4),[[start,...color,1],[progress,...color,1]]);
        assert.equal(arcs[0][0],6+84*progress);
        assert.equal(arcs[0][1]<points[0][1],aboveHorizon);
    }
    moonCard.setLunarPosition(null);
    assert.equal(status.text.trim(),'');
    const lunarForecast = repaint(moonPlot,96,56,null);
    assert.equal(lunarForecast.gradients.length,1);
    assert.equal(lunarForecast.arcs.length,0);
    assert.equal(lunarForecast.points.length,7);
    const [[,horizon], , ...curve] = lunarForecast.points;
    const elevations = curve.map(([,y]) => y);
    assert.ok(horizon > 28);
    assert.ok(Math.abs((Math.min(...elevations) + Math.max(...elevations)) / 2 - 28) < 1e-9);
    assert.ok(Math.abs((elevations[0] + elevations[1]) / 2 - horizon) < 1e-9);
    const elevationScale = (28 - 5.8) / Math.asinh(91 / 16);
    assert.ok(Math.abs(horizon - elevations[4] - Math.asinh(25 / 16) * elevationScale) < 1e-9);

    for (const direction of [-1, 1]) {
        const [,card] = widgets.astronomyTiles({lunar:{samples:[45,60,80].map(value => direction * value)},
            phase:{fraction:.5, name:'First quarter'}});
        const {points} = repaint(card.children[1],96,56,null);
        const [[,guide], , ...path] = points;
        assert.ok(guide > 0 && guide < 56);
        assert.ok(path.every(([,y]) => direction * (guide - y) > 0));
    }

    const [,edgeMoon] = widgets.astronomyTiles({lunar:{samples:[-91,70]},
        phase:{fraction:.5, name:'First quarter'}});
    const {arcs: edgeArcs} = repaint(edgeMoon.children[1],96,56,
        {progress:0.99, elevation:91, aboveHorizon:true});
    const [,markerY,glowRadius] = edgeArcs[0];
    assert.ok(markerY - glowRadius >= -1e-9 && markerY + glowRadius <= 56 + 1e-9);
}
{
    const {dayEvents, daylightDuration, lunarPhase, solarPosition, lunarPosition} = astronomy;
    const cityDate = new Clock(2026,10,27);
    const start = Date.UTC(2026,10,26,20); // Tehran fixture uses UTC+04:00.
    const hour = 3600000;
    const end = start+24*hour;
    const bounds = [start,end];
    const events = dayEvents(other.location.get_coords(),bounds);
    assert.ok(events.sun.rise>=start && events.sun.set<end && events.sun.rise<events.sun.set);
    assert.ok(events.moon.rise>=start && events.moon.rise<end);
    const rise = start+7*hour;
    const set = start+17*hour;
    const {solar} = events;
    assert.ok(solar.samples[0] < 0 && solar.samples.at(-1) < 0);
    assert.ok(Math.max(...solar.samples) > 25);
    assert.equal(solarPosition(solar,start).progress,0);
    const noon = solarPosition(solar,start+12*hour);
    assert.equal(noon.progress,.5);
    assert.equal(noon.elevation,solar.samples[(solar.samples.length-1)/2]);
    assert.equal(noon.isDay,true);
    assert.equal(solarPosition(solar,start-1),null);
    assert.equal(solarPosition(solar,end),null);
    for (const [crossing,isRising] of [[events.sun.rise,true],[events.sun.set,false]]) {
        const before = solarPosition(solar,crossing-60000);
        const after = solarPosition(solar,crossing+60000);
        assert.ok(Math.abs(solarPosition(solar,crossing).elevation) < .001);
        assert.equal(before.isDay,!isRising);
        assert.equal(after.isDay,isRising);
        assert.ok(before.progress < after.progress);
    }
    assert.equal(daylightDuration(bounds,rise,set,solar),10*hour);
    assert.equal(daylightDuration(bounds,set,rise,solar),14*hour);
    assert.equal(daylightDuration(bounds,rise,null,solar),17*hour);
    assert.equal(daylightDuration(bounds,null,set,solar),17*hour);
    assert.equal(daylightDuration(bounds,rise,null,null),null);
    assert.equal(daylightDuration(bounds,rise,set,null),10*hour);
    assert.equal(dayEvents([91,0],bounds),null);
    assert.equal(dayEvents(null,bounds),null);
    assert.equal(solarPosition(null,start),null);
    const polarCases = [[Date.UTC(2026,5,20,22),true],[Date.UTC(2026,11,20,23),false]];
    const peaks = [];
    for (const [midnight,isDay] of polarCases) {
        const polarBounds = [midnight,midnight+24*hour];
        const polar = dayEvents([69.65,18.96],polarBounds);
        assert.deepEqual(polar.sun,{rise:null,set:null});
        assert.ok(polar.solar.samples.every(elevation=>isDay ? elevation > 0 : elevation < 0));
        assert.equal(solarPosition(polar.solar,midnight+12*hour).isDay,isDay);
        assert.equal(daylightDuration(polarBounds,null,null,polar.solar),isDay ? 24*hour : 0);
        peaks.push(Math.max(...polar.solar.samples));
    }
    assert.ok(peaks[0]-peaks[1] > 40);

    const lunarDay = (day, coords = other.location.get_coords()) => {
        const midnight = Date.UTC(2026,10,day) - other.timezone * hour;
        return dayEvents(coords,[midnight,midnight+24*hour]);
    };
    for (const [day, expectedOrder, initiallyAbove] of [
        [14, ['rise','set'], false], [27, ['set','rise'], true],
        [17, ['rise'], false], [2, ['set'], true],
    ]) {
        const {moon,lunar,solar} = lunarDay(day);
        const ordered = Object.entries(moon).filter(([,time])=>time!==null).sort((a,b)=>a[1]-b[1]);
        assert.deepEqual(ordered.map(([event])=>event),expectedOrder);
        assert.equal(lunar.samples.length,145);
        assert.notDeepEqual(lunar.samples,solar.samples);
        const midnight = lunarPosition(lunar,lunar.start);
        assert.deepEqual(midnight,{progress:0,elevation:lunar.samples[0],aboveHorizon:initiallyAbove});
        assert.equal(lunarPosition(lunar,lunar.start+12*hour).elevation,lunar.samples[72]);
        assert.equal(lunarPosition(lunar,lunar.start-1),null);
        assert.equal(lunarPosition(lunar,lunar.end),null);
        for (const [event,time] of ordered) {
            const rising = event==='rise';
            assert.ok(time>=lunar.start && time<lunar.end);
            assert.ok(Math.abs(lunarPosition(lunar,time).elevation)<.001);
            assert.equal(lunarPosition(lunar,time-60000).aboveHorizon,!rising);
            assert.equal(lunarPosition(lunar,time+60000).aboveHorizon,rising);
        }
        const next = lunarDay(day+1).lunar;
        assert.equal(lunar.samples.at(-1),lunarPosition(next,lunar.end).elevation);
    }
    for (const [day,aboveHorizon] of [[14,false],[27,true]]) {
        const {moon,lunar} = lunarDay(day,[89,18.96]);
        assert.deepEqual(moon,{rise:null,set:null});
        assert.ok(lunar.samples.every(elevation=>(elevation>=0)===aboveHorizon));
        assert.equal(lunarPosition(lunar,lunar.start+12*hour).aboveHorizon,aboveHorizon);
    }

    const format = context.Format.timeOfDay;
    context.Format.timeOfDay = dt=>dt.format('%T');
    const cityTime = t=>clockTime(Math.round(t/1000)*1000,other.timezone).format('%T');
    const daily = {'2026-11-27':{sunrise:rise,sunset:set}};
    const values = times=>[times.children[0],times.children.at(-1)].map(row=>row.text.replace(/^(Rise|Set) /,''));
    const sunTimes = ()=>values(sunActors(page).times);
    page._syncExtra({...state,daily},other,cityDate);
    const cachedEvents = page._events;
    assert.equal(sunActors(page).title.text,'Sun');
    assert.deepEqual(sunTimes(),[cityTime(rise),cityTime(set)]);
    assert.equal(sunActors(page).daylight.text,'10h 0m daylight');
    assert.equal(sunActors(page).status.text.trim(),'');
    assert.equal(sunActors(page).plot.trajectoryPosition,null);
    const moon = moonActors(page);
    assert.equal(moon.title.text,'Moon');
    assert.equal(moon.title.can_focus,true);
    assert.equal(moon.title.accessible_name,
        'Moon. Lunar position, rise/set times and illumination are approximate astronomical calculations.');
    assert.equal(moon.status.text.trim(),'');
    assert.equal(moon.plot.trajectoryPosition,null);
    assert.equal(moon.plot.accessible_name,'Lunar elevation across the selected city-local day');
    assert.equal(moon.disk.accessible_name,'Schematic illuminated lunar disk');
    const phase = lunarPhase(start+12*hour);
    assert.equal(moon.illumination.text,`${(phase.fraction*100).toFixed(1)}% illuminated`);
    assert.equal(moon.phase.text,phase.name);
    assert.deepEqual(values(moon.times),[events.moon.rise,events.moon.set].map(t=>t===null?'No event':cityTime(t)));
    context.Format.timeOfDay = dt=>`Preference ${dt.format('%T')}`;
    page._syncExtra({...state,daily},other,cityDate);
    assert.deepEqual(sunTimes(),[rise,set].map(t=>`Preference ${cityTime(t)}`));
    assert.deepEqual(values(moonActors(page).times),[events.moon.rise,events.moon.set].map(t=>`Preference ${cityTime(t)}`));
    context.Format.timeOfDay = dt=>dt.format('%T');
    daily['2026-11-27'].sunset = end;
    page._syncExtra({...state,daily},other,cityDate);
    assert.equal(page._events,cachedEvents);
    assert.equal(sunActors(page).title.text,'Sun · approx.');
    assert.deepEqual(sunTimes(),[cityTime(rise),cityTime(events.sun.set)]);
    page._syncExtra({...state,daily:{}},other,cityDate);
    assert.deepEqual(sunTimes(),[cityTime(events.sun.rise),cityTime(events.sun.set)]);
    page._syncExtra({...state,daily:{}},other,new Clock(2026,10,28));
    assert.notEqual(page._events,cachedEvents);
    const tromso = {...other,timezone:2,location:{has_coords:()=>true,get_coords:()=>[69.65,18.96]}};
    page._syncExtra({...state,daily:{}},tromso,new Clock(2026,5,21));
    assert.deepEqual(sunTimes(),['No event','No event']);
    assert.equal(sunActors(page).daylight.text,'24h 0m daylight');
    page._syncExtra({...state,daily:{}},{...tromso,timezone:1},new Clock(2026,11,21));
    assert.deepEqual(sunTimes(),['No event','No event']);
    assert.equal(sunActors(page).daylight.text,'0h 0m daylight');
    const unavailable = {...other,location:{has_coords:()=>false}};
    page._syncExtra({...state,daily:{}},unavailable,cityDate);
    assert.deepEqual(sunTimes(),['—','—']);
    assert.equal(sunActors(page).daylight.text,'Daylight unavailable');
    assert.equal(sunActors(page).plot.accessible_name,'Solar trajectory unavailable');
    assert.equal(sunActors(page).status.text.trim(),'');
    assert.deepEqual(values(moonActors(page).times),['—','—']);
    assert.equal(moonActors(page).plot.accessible_name,'Lunar trajectory unavailable');
    assert.equal(moonActors(page).plot.trajectoryPosition,null);

    const savedNow = now;
    const bucharest = {...local, timezone:2};
    now = Date.UTC(2026,10,26,3,27);
    page._syncExtra(state,bucharest,cityDate);
    assert.equal(moonActors(page).illumination.text,'88.7% illuminated');
    now += 24*hour; // 05:27 in Bucharest on the selected date.
    page._syncExtra(state,bucharest,cityDate);
    assert.equal(moonActors(page).illumination.text,'90.7% illuminated');
    assert.equal(moonActors(page).phase.text,'Waning gibbous');
    now = savedNow;
    context.Format.timeOfDay = format;
    page._syncExtra(state,local,new Clock(2026,10,26));
    console.log('PASS: extracted astronomy, city-local events, provider precedence, solar fallback and Moon rendering.');
}
assert.match(page._astroHost.style,/padding: 5px 8px/);
assert.match(page._supplementTile.style,/padding: 5px 8px/);
assert.match(page._detailsHost.children[0].style,/padding: 5px 8px/);
for(const width of [480,592,740,1184]){
 const sizes=cardWidths(width,[120,120],5);
 assert.equal(sizes[0]+sizes[1]+5,width);assert.ok(sizes[0]>sizes[1]);
 const layout=new DetailRowLayout();const a=new Actor(),b=new Actor();
 a.get_preferred_width=()=>[120,180];b.get_preferred_width=()=>[120,180];
 a.get_preferred_height=w=>[w>=250?280:300,w>=250?300:320];b.get_preferred_height=()=>[260,310];
 const group=new Actor();group.add_child(a);group.add_child(b);
 const height=layout.vfunc_get_preferred_height(group,width)[1];assert.ok(height>=310);
 layout.vfunc_allocate(group,{x1:0,y1:0,get_width:()=>width,get_height:()=>height});
 assert.equal(a.box.x2+5,b.box.x1);assert.equal(b.box.x2,width);assert.equal(a.box.y2,b.box.y2);
}
assert.deepEqual(Array.from(cardWidths(400,[100,210],5)),[185,210]);
console.log('PASS: Dashboard card hierarchy, expandable Dashboard plots and forecast rows, aligned detail allocations and fixed card spacing.');
for (const preset of [580,620]) {
    syncTestPageHeight(page,preset===620);
    for (const mode of ['Wind','Humidity','Rain']) {
        page._metricButtons.get(mode).clicked();
        assert.equal(page._alternate.children.length,2);
        assert.equal(page._alternate.y_expand,true);
        assert.equal(page._alternate.children[0].y_expand,true);
        assert.equal(page._alternate.children[0].style,page._weatherGraph._plot.style);
        assert.equal(page._alternate.style,page._weatherGraph.style);
        assert.equal(page._cityCredit.text,'Data: Open-Meteo · CAMS ENSEMBLE');
    }
}
page._metricButtons.get('Temperature').clicked();assert.equal(page._alternate.visible,false);assert.equal(page._weatherGraph.visible,true);forecastButton(page._strip.children[1]).clicked();assert.equal(page._weatherGraph.hours.length,24);assert.equal(networkCalls,2);
const dashboardDate = page._date;
page._metricButtons.get('Humidity').clicked();
const currentTimers = [...page.timers];
const currentEvents = page._events;
const displayedPollen = page._pollenButton;
page._dashboardToggle.clicked();
assert.equal(page.pageHeight,LARGE_PAGE_HEIGHT);
assert.equal(page.preferredWidth,null);
assert.equal(page._sidebar.visible,false);
assert.ok(page._sidebar.children.includes(page._strip));
assert.ok(page._strip.children.every(entry=>entry.forecastButton));
assert.equal(page._date,dashboardDate);
assert.equal(page._dateLabel.text,'Forecast');
assert.equal(page._weatherGraph.visible,true);
assert.equal(page._overviewTint.visible,true);
assert.equal(page._weatherGraph.overview,true);
assert.deepEqual(page._weatherTop.children,[page._overviewConditions,page._weatherSummary,page._weatherDetails]);
assert.deepEqual(page._overviewConditions.children,[page._sky,page._weatherNow]);
assert.deepEqual(page._weatherNow.children,[page._weatherBig]);
assert.equal(page._weatherGraph._plot.style,null);
const [feels, wind, humidity, rain] = page._weatherDetails.children;
assert.deepEqual([feels,wind,humidity,rain].map(row=>row.children[1].text),
    ['Feels like -6°','Wind 10 km/h','Humidity 80%','Rain 20%']);
const [umbrella] = rain.children;
assert.ok(umbrella.gicon);
assert.equal(umbrella.icon_size,humidity.children[0].icon_size);
assert.equal(rain.accessible_name,'Rain 20% · 12:00–13:00');
assert.equal(page._rainTooltip.visible,false);
Object.assign(rain,{
    hover:true, width:85, height:16,
    get_transformed_position:()=>[160,65],
    has_key_focus:()=>false,
});
Object.assign(page._rainTooltipLayer,{width:560,height:110,transform_stage_point:(x,y)=>[true,x,y]});
page._rainTooltip.show = () => {page._rainTooltip.visible=true;};
rain['notify::hover']();
assert.equal(page._rainTooltip.visible,true);
assert.equal(page._rainTooltip.text,'12:00–13:00');
rain.hover = false;
rain['notify::hover']();
assert.equal(page._rainTooltip.visible,false);
assert.equal(page._weatherGraph.hours.length,24);
assert.equal(page._weatherGraph.hours[0].time,base+86400000);
assert.equal(page._weatherGraph.hours.at(-1).time,base+47*3600000);
assert.equal(page._weatherGraph.hours[0].celsius,-4);
assert.equal(page._weatherBig.text,`${days[1].day.temp}°`);
assert.equal(page._weatherSummary.text,`${days[1].day.summary}  ·  ↑8° ↓-4°`);
assert.ok(!page._detailPair.visible && !page._sidebar.visible && !page._metricSelector.visible);
assert.equal(page._events,currentEvents);
assert.equal(page._pollenButton,displayedPollen);
assert.deepEqual([...page.timers],currentTimers);
assert.equal(page._supplement.session,initialSession);
assert.equal(networkCalls,2);
intensity=0;
settingSignals.get('changed::local-intensity')();
assert.equal(page._overviewTint.visible,false);
assert.equal(page._weatherGraph.visible,true);
assert.equal(page._sky.playing,true);
const dashboardRows = page._strip.get_children().slice();
page._dashboardToggle.clicked();
assert.equal(page._strip.children[1],dashboardRows[1]);
assert.equal(forecastButton(page._strip.children[1]).checked,true);
assert.match(page._weatherView.style,/background-color: rgba\(18, 52, 86, 0\)/);
forecastButton(dashboardRows[0]).clicked();
assert.equal(forecastButton(dashboardRows[0]).checked,true);
assert.equal(forecastButton(dashboardRows[1]).checked,false);
page._dashboardToggle.clicked();
assert.equal(page._dateLabel.text,'');
assert.equal(page._weatherBig.text,'3°');
assert.equal(page._weatherGraph.hours.length,10);
assert.equal(page._weatherGraph.hours[0].time,now);
intensity=100;
settingSignals.get('changed::local-intensity')();
assert.equal(page._overviewTint.visible,true);
page._dashboardToggle.clicked();
forecastButton(dashboardRows[1]).clicked();
assert.equal(page._strip.children[1],dashboardRows[1]);
assert.equal(page.pageHeight,620);
assert.equal(page._date,dashboardDate);
assert.equal(page._metric,'Humidity');
assert.equal(page._sidebar.visible,true);
assert.equal(page._strip.children.length,7);
assert.equal(page._overviewTint.visible,false);
assert.equal(page._weatherGraph.overview,false);
const dateGroup = page._header.children[0];
assert.deepEqual(page._header.children,[dateGroup,page._dashboardToggle]);
assert.deepEqual(dateGroup.children,[page._dateLabel,page._cityTimeLabel]);
assert.equal(page._dateLabel.x_align,context.Clutter.ActorAlign.START);
assert.deepEqual(page._weatherTop.children,[page._dashboardHero.view]);
assert.deepEqual(page._dashboardHero.current.children,[page._dashboardHero.illustration,page._weatherNow]);
assert.equal(page._dashboardHero.illustration.child,page._sky);
assert.equal(page._dashboardHero.illustration.x_expand,false);
assert.equal(page._weatherNow.x_expand,true);
assert.equal(page._dashboardHero.readings.x_align,context.Clutter.ActorAlign.CENTER);
assert.deepEqual(page._dashboardHero.readings.children,[page._weatherDetails]);
const [conditionsColumns,conditionsRule] = page._dashboardHero.view.children;
assert.equal(conditionsColumns.layout_manager.homogeneous,true);
assert.equal(conditionsColumns.children[1].x_expand,true);
assert.equal(conditionsRule.x_align,context.Clutter.ActorAlign.CENTER);
assert.equal(conditionsRule.style,'padding: 6px 0;');
assert.match(page._dashboardHero.view.style,/padding: 0 2px 6px;/);
assert.ok(page._weatherView.style.endsWith(widgets.dashboardCardStyle));
assert.ok(page._skeletonCard.style.endsWith(widgets.dashboardCardStyle));
const skeletonRight = page._skeletonCard.children[0].children[0].children[1];
assert.equal(skeletonRight.x_expand,true);
assert.equal(skeletonRight.children[0].x_align,context.Clutter.ActorAlign.CENTER);
assert.ok(page._weatherDetails.children.every(row=>row.children[2].x_align===context.Clutter.ActorAlign.END));
assert.deepEqual(Array.from(page._weatherDetails.children[0].vfunc_get_preferred_height(120)),[19,20]);
const forecastColumns = entry => forecastButton(entry).child.children;
const forecastArt = entry => forecastColumns(entry)[1];
function assertForecastColumns(entry) {
    const button = forecastButton(entry);
    const columns = forecastColumns(entry);
    assert.equal(columns.length,3);
    assert.equal(entry.x_expand,true);
    assert.equal(button.x_expand,true);
    assert.equal(button.child.style,'spacing: 0;');
    const [date,artwork,range] = columns;
    assert.equal(date.style,'width: 3.8em;');
    assert.equal(date.x_expand,false);
    assert.equal(date.children.length,2);
    assert.ok(date.children.every(label=>label.x_align===context.Clutter.ActorAlign.START));
    assert.match(artwork.style,/width: 42px; height: 42px/);
    assert.match(artwork.style,/margin-right: 12px;/);
    assert.equal(artwork.x_expand,false);
    assert.equal(artwork.x_align,context.Clutter.ActorAlign.CENTER);
    assert.equal(artwork.y_align,context.Clutter.ActorAlign.CENTER);
    assert.equal(range.x_expand,true);
}
const artRow = widgets.forecastRow({day:days[0].day,icon:'weather-clear-symbolic',calendarDate:'Nov 26'},
    'Today',true,null,()=>{});
const fallbackRow = widgets.forecastRow({day:days[0].day,icon:'weather-severe-alert-symbolic',calendarDate:'Nov 26'},
    'Today',true,null,()=>{});
assert.ok(forecastArt(artRow).gicon);
assert.equal(forecastArt(artRow).fallback_icon_name,'weather-clear-symbolic');
assert.equal(forecastArt(fallbackRow).icon_name,'weather-severe-alert-symbolic');
for (const row of page._strip.children) {
    assertForecastColumns(row);
    assert.equal(forecastArt(row).icon_size,42);
}
assert.deepEqual(page._weatherNow.children,[page._weatherBig,page._weatherSummary]);
assert.equal(page._weatherDetails.children.length,4);
assert.equal(page._weatherGraph.hours.length,24);
assert.equal(networkCalls,2);
const reusedSky = page._sky;
for (const dashboard of [false,true,false,true]) {
    const starts = reusedSky.starts;
    // Delay the icon's map notification until after the new layout renders.
    reusedSky._icon.mapped = false;
    page._dashboardToggle.clicked();
    assert.equal(page._dashboard,dashboard);
    assert.equal(page._sky,reusedSky);
    assert.equal(reusedSky.playing,false);
    assert.equal(reusedSky.starts,starts);
    reusedSky._icon.mapped = true;
    reusedSky._icon['notify::mapped']();
    reusedSky._icon['notify::mapped']();
    assert.equal(reusedSky.playing,true);
    assert.equal(reusedSky.starts,starts+1);
}
reusedSky._icon.mapped = false;
reusedSky._icon['notify::mapped']();
assert.equal(reusedSky.playing,false);
reusedSky._icon.mapped = true;
reusedSky._icon['notify::mapped']();
assert.equal(reusedSky.playing,true);
animations = false;
settings.cb();
assert.equal(reusedSky.playing,false);
animateSky = false;
animations = true;
settings.cb();
assert.equal(reusedSky.playing,false);
assert.equal(reusedSky.animatedArtwork,false);
animateSky = true;
settingSignals.get('changed::local-weather-animation')();
assert.equal(reusedSky.playing,true);
assert.equal(reusedSky.animatedArtwork,true);
animateSky = false;
settingSignals.get('changed::local-weather-animation')();
assert.equal(reusedSky.playing,false);
assert.equal(reusedSky.animatedArtwork,false);
animateSky = true;
settingSignals.get('changed::local-weather-animation')();
assert.equal(networkCalls,2);
forecastButton(page._strip.children[5]).clicked();
assert.equal(forecastButton(page._strip.children[5]).checked,true);
assert.equal(forecastButton(page._strip.children[5]).forecastDivider.opacity,0);
assert.equal(forecastButton(page._strip.children[6]).forecastDivider.opacity,0);
assert.equal(forecastButton(page._strip.children[4]).forecastDivider.opacity,255);
page._dashboardToggle.clicked();
assert.equal(page._date,+days[0].date);
assert.equal(page._weatherGraph.hours[0].time,now);
page._dashboardToggle.clicked();
assert.equal(forecastButton(page._strip.children[0]).checked,true);
assert.equal(page._date,+days[0].date);
assert.equal(page._metric,'Humidity');

// A stale usable cache is eligible for refresh. Date buttons and the
// expand/collapse controls should leave refresh eligibility alone.
const freshClock = now;
const cachedWeather = page._supplement.state('weather');
const dateTimers = [...page.timers];
now = cachedWeather.until + 1;
assert.equal(page._supplement.gate('weather').reason,'ready');
assert.equal(page._supplement.state('weather').stale,true);
forecastButton(page._strip.children[1]).clicked();
page._dashboardToggle.clicked();
assert.equal(page._date,+days[1].date);
page._dashboardToggle.clicked();
forecastButton(page._strip.children[2]).clicked();
assert.equal(page._date,+days[2].date);
page._dashboardToggle.clicked();
assert.equal(page._date,+days[2].date);
assert.equal(page._supplement.state('weather').rows,cachedWeather.rows);
assert.equal(page._supplement.session,initialSession);
assert.equal(page._supplement.pending.size,0);
assert.deepEqual([...page.timers],dateTimers);
assert.equal(networkCalls,2);
now = freshClock;
page._dashboardToggle.clicked();
assert.equal(page._dashboard,true);
page._citySelector.clicked();
assert.equal(page._picker.visible,true);
page._pickerList.children[2].clicked();
assert.equal(page._selectedCity,other);
assert.equal(page._selectorLabel.text,'Tehran');
assert.equal(page._message.visible,false);
assert.equal(page._skeleton.visible,true);
assert.equal(page._scroll.visible,false);
assert.equal(networkCalls,2); // global endpoint gap
assert.equal(page._message.text,'Waiting for request limit…');assert.equal(page._cityName.text,'Waiting for request limit…');assert.equal(page._skeletonSidebar.children[1].children.length,7);assert.equal(page.timers.get('weather-eligibility').at,now+3000);now+=2999;page._sync();assert.equal(networkCalls,2);now+=1;page.fire('weather-eligibility');assert.equal(networkCalls,4);assert.equal(page._message.text,'Loading forecast…');assert.equal(page._cityName.text,'Loading forecast…');assert.equal(page._skeleton.visible,true);const switched=pending.slice(-2);const closedSession=page._supplement.session;page.active=false;page.onDeactivate();assert.equal(page._pulse.timeline,null);assert.equal(page._supplement.session,null);assert.equal(closedSession.aborted,true);assert.ok(switched.every(r=>r.token.cancelled));assert.equal(page._sky.playing,false);assert.equal(locationDisconnections,1);respond(switched[0],fixture);assert.equal(page._supplement.key,null);assert.equal(page._supplement.state('weather'),null);
console.log('PASS: standalone WeatherPage loads without any Calendar object; real renderer, all 4 graphs, pollen, city picker, source attribution, no date requests, switching and cancellation.');
const policy=new SupplementCache(()=>{});now+=60000;const key='44.43,26.10';policy.ensure(key);const r=pending.slice(-2);respond(r[0],fixture);respond(r[1],{hourly:{time:[base/1000],european_aqi:[10]}});const fresh=policy.state('weather');assert.equal(fresh.current.temperature_2m,3);assert.equal(fresh.until,now+3600000);const before=networkCalls;policy.ensure(key);assert.equal(networkCalls,before);now+=3600000;policy.ensure(key);const fail=pending.slice(-2)[0];fail.message.get_response_headers=()=>({get_one:n=>n==='Retry-After'?'1800':null});respond(fail,{},429);assert.equal(policy.state('weather').current.temperature_2m,3);assert.equal(policy.state('weather').stale,true);assert.equal(policy.blocked.get('weather'),now+1800000);policy.stop();policy.destroy();
console.log('PASS: existing cache, fresh response reuse, stale full payload retention, Retry-After and resource cleanup.');

const cal=fs.readFileSync(new URL('src/pages/calendar.js', extension),'utf8');
assert.doesNotMatch(cal,/import .*weather|_weather|CityWeather|_sky|_showingWeather/i);
for(const name of ['_buildMonth','_buildAgenda','_buildWorld','_tickWorld','_scheduleAlarm','_renderAgenda','_loadCalendars'])assert.match(cal,new RegExp(name+'\\('));
console.log('PASS: Calendar has no weather references and retains event, alarm, month and clock methods.');

const cache=new SupplementCache(()=>{});cache.ensure("44.43,26.10");const session=cache.session;cache.stop();assert.equal(cache.session,null);assert.equal(session.aborted,true);cache.destroy();
console.log("PASS: release HTTP session on close, retain exact layout and data tests.");

// Verify gates, including staggered endpoints, cancellation and rolling budget.
const g=new SupplementCache(()=>{});now+=60000;g.ensure(key);const old=g.pending.size;assert.equal(old,2);assert.equal(g.retryAt(),Infinity);
const second='52.37,4.89';now+=5000;g.ensure(second);assert.equal(g.pending.size,0);assert.equal(g.retryAt(),now+10000);assert.equal(g.status('weather'),'Waiting for request limit…');
now+=10000;g.ensure(second);assert.equal(g.pending.size,2);g.ensure(key);assert.equal(g.pending.size,0);assert.equal(g.retryAt(),now+50000); // cancellation at t=5, expires t=65 (50s after t=15)

assert.equal(g.status('weather'),'Waiting for retry cooldown…');now+=50000;g.ensure(key);assert.equal(g.pending.size,2);g.stop();g.destroy();
const b=new SupplementCache(()=>{});b.select(key);b.requests=Array(240).fill(now-86400000+13000);b.blocked.set('weather',now+20000);assert.equal(b.retryAt(),now+13000);assert.equal(b.status('air'),'Daily request limit reached');const n=networkCalls;b.ensure(key);assert.equal(networkCalls,n);now+=13000;b.ensure(key);assert.equal(networkCalls,n+1);assert.equal(b.retryAt(),now+7000);assert.equal(b.status('weather'),'Provider backoff · retry scheduled');now+=7000;b.ensure(key);assert.equal(networkCalls,n+2);b.destroy();
const x=new SupplementCache(()=>{});x.select(key);x.failure(`${key}:weather`,'weather',429,1800000,now);assert.equal(x.gate('weather').at,now+1800000);x.failure(`${key}:air`,'air',403,0,now);assert.equal(x.retryAt(),now+1800000);assert.equal(x.gate('air').at,now+86400000);x.destroy();
assert.equal(page.timers.has('weather-eligibility'),false);
console.log('PASS: eligibility deadlines, endpoint independence, cancellation, budget and provider backoff; active-page timer replacement and cancellation.');

// Missing location is a message rather than a forecast skeleton or request.
const noLocation=new WeatherPage();const savedLocation=info.get_location;info.get_location=()=>null;cities=[];
noLocation._init(null,{get_boolean:()=>true,get_int:()=>100},{height:580});assert.equal(noLocation._skeleton,undefined);
const beforeMissing=networkCalls;noLocation.active=true;noLocation.onActivate();assert.equal(networkCalls,beforeMissing);assert.equal(noLocation._message.visible,true);assert.equal(noLocation._skeleton,undefined);noLocation.active=false;noLocation.onDeactivate();info.get_location=savedLocation;
console.log('PASS: skeleton created on demand, separate from real forecast, seven forecast rows, partial air loading, and no-location message.');

const blocked=new widgets.LoadingPulse({mapped:true});const bars=[new Actor(),new Actor()];blocked.sync(bars,true);const running=blocked.timeline;blocked.sync(bars,true);assert.equal(blocked.timeline,running);blocked.stop(false);running.frame(running,400);assert.equal(blocked.timeline,null);assert.equal(running.running,false);
console.log('PASS: independent component bindings, single pulse, visible bars only, mapped/animation preference, partial data, and stop on close.');

// Manual intent persists through the short retry, but is consumed separately by each endpoint.
const manual=new SupplementCache(()=>{});now+=60000;manual.ensure(key);const initialCount=networkCalls;now+=1000;manual.ensure(second,now,true);assert.equal(networkCalls,initialCount);assert.equal(manual.retryAt(),now+2000);now+=1999;manual.ensure(second);assert.equal(networkCalls,initialCount);now+=1;manual.ensure(second);assert.equal(networkCalls,initialCount+2);assert.equal(manual.manual.size,0);
manual.ensure('1,2');assert.equal(manual.retryAt(),now+15000);manual.destroy();
const back=new SupplementCache(()=>{});now+=60000;back.ensure(key);now+=3000;back.ensure(second,now,true);back.ensure(key,now,true);assert.equal(back.status('weather'),'Waiting for retry cooldown…');assert.equal(back.retryAt(),now+60000);back.destroy();
const limited=new SupplementCache(()=>{});now+=60000;limited.ensure(key);limited.blocked.set('weather',now+900000);limited.requests=Array(240).fill(now);limited.ensure(second,now,true);assert.equal(limited.gate('weather').reason,'budget');assert.equal(limited.pending.size,0);limited.destroy();
const cached=new SupplementCache(()=>{});now+=60000;cached.ensure(key);const cr=pending.slice(-2);respond(cr[0],fixture);respond(cr[1],{hourly:{time:[base/1000],european_aqi:[10]}});cached.ensure(second,now,true);cached.ensure(key,now,true);assert.equal(cached.manual.size,0);cached.destroy();
// Both presentation modes use the same component factories, layout and labels.
const sharedBars=[];const bar=(...args)=>{const a=widgets.skeletonBar(...args);sharedBars.push(a);return a;};
const loadedDetails=widgets.weatherDetails({pressureText:'1021 hPa',dew:'2°C',visText:'10 km',uv:.5});
const loadingDetails=widgets.weatherDetails({},bar);
assert.equal(loadedDetails.style,loadingDetails.style);
assert.deepEqual(metricCells(loadedDetails).map(cell=>cell.children[1].children[0].text),
    ['Visibility','Pressure','Dew point','UV index']);
assert.deepEqual(metricCells(loadedDetails).map(cell=>cell.style),metricCells(loadingDetails).map(cell=>cell.style));
for (const cell of metricCells(loadedDetails)) {
    assert.equal(cell.children[0].icon_size,21);
    assert.ok(cell.children[0].gicon);
}
const rules = surface => [
    ...gridRows(surface).map(row=>{
        const [columns,delimiter] = row.children;
        assert.equal(columns.layout_manager.homogeneous,true);
        assert.equal(delimiter.x_align,context.Clutter.ActorAlign.CENTER);
        assert.equal(delimiter.style,'padding: 5px 0;');
        return delimiter.children[0].style;
    }),
    surface.children[1].style,
];
assert.deepEqual(rules(loadedDetails.children[1]),rules(loadingDetails.children[1]));
assert.deepEqual(rules(loadedDetails.children[1]),rules(page._dailyConditions.grid.children[0]));
assert.match(rules(loadedDetails.children[1])[0],/width: 1px/);
assert.equal(rules(loadedDetails.children[1])[0],rules(loadedDetails.children[1])[1]);
assert.match(rules(loadedDetails.children[1])[2],/height: 1px/);
const forecastHeading = page._sidebar.children[0];
for (const heading of [loadedDetails.children[0],page._supplementTile.children[0],forecastHeading])
    assert.equal(heading.children[0].icon_size,15);
assert.match(page._sidebar.style,/padding: 7px 2px;/);
assert.match(forecastHeading.style,/padding: 0 5px;/);
assert.equal(page._skeletonSidebar.style,page._sidebar.style);
assert.equal(page._skeletonSidebar.children[0].style,forecastHeading.style);
assert.deepEqual(cellValues(metricCells(loadedDetails)[3]).map(actor=>actor.text),['0.5','Low']);
const placeholderEntry = widgets.forecastRow(null,null,false,null,null,bar);
const placeholder = forecastButton(placeholderEntry);
assert.equal(placeholder.reactive,false);
assert.equal(placeholder.can_focus,false);
assert.equal(placeholder.clicked,undefined);
assertForecastColumns(placeholderEntry);
assert.equal(placeholder.y_expand,true);
assert.match(placeholder.style,/border-radius: 8px; padding: 3px 4px;/);
assert.doesNotMatch(placeholder.style, /border(?:-top)?:/);
widgets.setForecastSelected(placeholder,true);
assert.match(placeholder.style,/border-radius: 8px; padding: 2px 3px; border: 1px solid rgba\(151,199,255,0.25\)/);
const separatedEntry = widgets.forecastRow(null,null,false,null,null,bar,true);
const separated = forecastButton(separatedEntry);
const [separator, rowButton] = separatedEntry.children;
assert.equal(rowButton,separated);
assert.equal(separator,separated.forecastDivider);
assert.match(separator.style,/height: 1px; margin: 1px 11px 0;/);
assert.ok(!separated.child.contains(separated.forecastDivider));
assert.equal(separated.forecastDivider.opacity,255);
assert.doesNotMatch(separated.style,/border(?:-top)?:/);
widgets.setForecastSelected(separated,false,true);
assert.equal(separated.forecastDivider.opacity,0);
widgets.setForecastSelected(separated,true);
assert.equal(separated.forecastDivider.opacity,0);
widgets.setForecastSelected(separated,false);
assert.equal(separated.forecastDivider.opacity,255);
assert.doesNotMatch(widgetSource,/import .*weatherGraph/);
console.log('PASS: shared card and row layout, disabled placeholder forecast buttons, explicit graph ownership, manual-only 3s eligibility, automatic 15s spacing, cache hits, budget and cancellation gates.');

// Drive the actual pager methods with controllable transitions. Completed or
// interrupted animations must bring the pager to the last selected page's size.

for (const large of [false,true]) {
    for (const animate of [false,true]) {
        animations = animate;
        const regularHeight = large ? LARGE_PAGE_HEIGHT : PAGE_HEIGHT;
        const regularWidth = large ? LARGE_WIDTH : EXPANDED_WIDTH;
        const overview = new WeatherPage();
        overview._init(null,{get_boolean:()=>true,get_int:()=>100},{height:PAGE_HEIGHT});
        const regular = [new Actor({name:'timer',extraHeight:0}),new Actor({name:'calendar',extraHeight:0})];
        const pages = [regular[0],overview,regular[1]];
        const pendingSlides = new Map();
        for (const actor of pages) {
            actor.available = true;
            actor.show = () => {actor.visible=true;};
            actor.ease = transition => pendingSlides.set(actor,transition);
            actor.remove_all_transitions = () => {
                const transition = pendingSlides.get(actor);
                pendingSlides.delete(actor);
                transition?.onStopped();
            };
            actor.setActive = active => {
                if (active && actor === overview)
                    actor._setDashboard(false);
            };
        }

        const view = new ExpandedView();
        const sizeSignals = [];
        Object.assign(view,{
            _pages:pages, _index:0, _active:true, _width:EXPANDED_WIDTH,
            _pagerArea:{height:PAGE_HEIGHT}, _room:{monitor:Infinity,shoulder:0,side:0},
            _headerWidth:()=>0, _endOpenWarm(){}, _syncPage(){}, _roomWidth:()=>Infinity,
            emit(signal) {
                if (signal === 'width-changed' || signal === 'height-changed')
                    sizeSignals.push([this.preferredWidth,this.pageHeight]);
            },
        });
        overview.connect('width-changed',()=>{if(view.page===overview)view._syncWidth();});
        overview.connect('extra-height-changed',()=>{
            view._syncPageHeights();
            if(view.page===overview)view.syncHeight();
        });
        view.large = large;
        sizeSignals.length = 0;

        const dimensions = () => [view.preferredWidth,view.pageHeight];
        for (const tab of ['weather','calendar','weather','timer','weather']) {
            view.showPage(tab);
            assert.deepEqual(dimensions(),[regularWidth,regularHeight]);
            assert.equal(view._pagerArea.height,regularHeight);
        }
        assert.deepEqual(sizeSignals,[]);

        overview._dashboardToggle.clicked();
        assert.deepEqual(dimensions(),large ? [860,620] : [720,580]);
        overview.fitHeight(440.8);
        assert.deepEqual(dimensions(),[large ? 860 : 720,440]);
        assert.equal(overview._scroll.vscrollbar_policy,context.St.PolicyType.AUTOMATIC);
        view.large = !large;
        assert.deepEqual(dimensions(),[large ? 720 : 860,440]);
        assert.match(overview._weatherGraph._plot.style,large ? /height: 53px/ : /height: 61px/);
        view.large = large;
        overview.fitHeight(Infinity);
        assert.deepEqual(dimensions(),large ? [860,620] : [720,580]);
        overview._dashboardToggle.clicked();
        assert.deepEqual(dimensions(),[regularWidth,regularHeight]);

        overview._dashboardToggle.clicked();
        view.showPage('calendar');
        assert.deepEqual(dimensions(),[regularWidth,regularHeight]);
        view.showPage('weather');
        assert.equal(overview._dashboardToggle.accessible_name,'Expand dashboard');
        assert.deepEqual(dimensions(),[regularWidth,regularHeight]);
        for (const [actor,transition] of pendingSlides) {
            pendingSlides.delete(actor);
            transition.onStopped();
            transition.onComplete?.();
        }
        assert.equal(view._pagerArea.height,regularHeight);
        assert.equal(view._width,regularWidth);
    }
}
animations = true;
console.log('PASS: Weather Overview shares the regular panel allocation across rapid tab changes, both size presets and both animation settings.');

{
    const icons = {
        'clear-day': 'clear', 'clear-night': 'clear-night', 'solar-dawn': 'clear-night',
        'solar-dusk': 'clear-night', 'partly-cloudy': 'few-clouds',
        overcast: 'overcast', fog: 'fog', drizzle: 'showers-scattered', rain: 'showers',
        'heavy-rain': 'showers', 'freezing-rain': 'showers', snow: 'snow', 'heavy-snow': 'snow',
        thunderstorm: 'storm', 'extreme-hot': 'clear', 'extreme-cold': 'overcast',
        'constant-temperature': 'overcast', 'narrow-range': 'few-clouds', 'wide-range': 'clear',
        'midnight-crossing': 'few-clouds-night', 'missing-hourly-data': 'overcast',
        'missing-pollen': 'few-clouds',
    };
    const fixtures = new URL('fixtures/weather/', import.meta.url);
    assert.deepEqual(fs.readdirSync(fixtures).sort(),
        [...Object.keys(icons), 'loading', 'provider-failure'].map(name => `${name}.json`).sort());
    const readFixture = name => fs.readFileSync(new URL(`${name}.json`, fixtures));
    const shellClient = Weather.shellClient;
    const Session = Soup.Session;
    const errors = [];
    let scenario = 'clear-day';
    let privateSession = false;
    let loadBytes = readFixture;
    let reads = 0;
    Object.assign(GLib, {
        getenv: name => ({
            ISLE_DEVKIT_PRIVATE: privateSession ? '1' : null,
            ISLE_DEVKIT_WEATHER_SCENARIO: scenario,
        })[name],
        TimeZone: {new_offset: seconds => seconds / 3600},
        get_user_data_dir: () => '/private/data',
        build_filenamev: parts => parts.join('/'),
        file_get_contents: path => {
            assert.equal(path, '/private/data/isle-weather-fixture.json');
            reads++;
            return [true, loadBytes(scenario)];
        },
    });
    context.console = {error: message => errors.push(message)};
    const outsideDevkit = new SupplementCache(() => {});
    assert.equal(outsideDevkit.simulation, null);
    assert.equal(reads, 0);
    outsideDevkit.destroy();

    privateSession = true;
    Weather.shellClient = () => assert.fail('Simulation must not access the native weather client');
    Soup.Session = class {constructor() {assert.fail('Simulation must not construct a Soup session');}};
    const target = {
        name: 'Kolkata', timezone: 5.5,
        location: {has_coords: () => true, get_coords: () => [22.57, 88.36], equal(other) {return other === this;}},
    };
    cities = [target];
    const calls = networkCalls;
    const realNow = now;
    now = Date.UTC(2035, 5, 1);
    const activate = () => {
        const weather = new WeatherPage();
        weather.connect('extra-height-changed',()=>syncTestPageHeight(weather));
        weather._init(null, {get_boolean: () => true, get_int: () => 100}, {height: PAGE_HEIGHT});
        weather.active = true;
        weather.onActivate();
        return weather;
    };
    const deactivate = weather => {
        assert.equal(weather._supplement.cache.size, 0);
        assert.equal(weather._supplement.pending.size, 0);
        assert.equal(weather._supplement.session, null);
        assert.equal(weather._supplement.retryAt(), Infinity);
        assert.equal(weather.timers?.has('weather-refresh') ?? false, false);
        assert.equal(weather.timers?.has('weather-eligibility') ?? false, false);
        weather.active = false;
        weather.onDeactivate();
        assert.equal(weather._supplement.state('weather'), null);
        weather.destroy();
        assert.equal(networkCalls, calls);
    };
    const temperatures = hours => Array.from(hours, hour => hour.value);
    const span = hours => Math.max(...temperatures(hours)) - Math.min(...temperatures(hours));
    for (const [name, icon] of Object.entries(icons)) {
        scenario = name;
        const weather = activate();
        const fixture = JSON.parse(readFixture(name));
        const {hourly,daily} = fixture.weather;
        const hourlyAmounts = new Map(hourly.time.map((time,i) => [time,hourly.precipitation[i]]));
        const expectedTotals = daily.time.map(day => {
            // Samples end at their timestamps, so tomorrow's 00:00 closes this day.
            const amounts = Array.from({length:24},(_,hour) => hourlyAmounts.get(day + (hour + 1) * 3600));
            if (!amounts.every(Number.isFinite))
                return null;
            return amounts.reduce((total,amount) => total + Math.round(amount * 10),0) / 10;
        });
        assert.deepEqual(daily.precipitation_sum,expectedTotals,name);
        if (name === 'heavy-rain')
            assert.deepEqual(expectedTotals,[216,217.5,219,213,214.5,216,null]);
        const wmo = fixture.weather.current.weather_code;
        const clock = (fixture.now - 7200) * 1000;
        const supplement = weather._supplement;
        assert.equal(weather._cityTimeLabel.visible,true);
        assert.equal(supplement.forecastTime(), clock, name);
        assert.equal(supplement.state('weather').current.weather_code, wmo, name);
        assert.equal(weather._selectorLabel.text, 'Bucharest');
        assert.equal(weather._sky.icon, `weather-${icon}-symbolic`, name);
        assert.equal(weather._weatherGraph.hours[0].time, clock, name);
        const rolling = weather._weatherGraph.hours;
        assert.equal(rolling.length, name === 'missing-hourly-data' ? 6 : 10, name);
        if (name === 'midnight-crossing') {
            assert.equal(rolling[1].icon, 'weather-few-clouds-night-symbolic');
            assert.equal(rolling[2].icon, 'weather-overcast-symbolic');
            const timeLabel = weather._cityTimeLabel;
            const dateGroup = weather._header.children[1];
            assert.deepEqual(weather._header.children,
                [weather._citySelector,dateGroup,weather._cityCredit,weather._dashboardToggle]);
            assert.deepEqual(dateGroup.children,[weather._dateLabel,timeLabel]);
            assert.equal(weather._dateLabel.visible,false);
            assert.equal(weather._cityCredit.visible,true);
            assert.equal(weather._cityCredit.text,'Data: Open-Meteo · CAMS ENSEMBLE');
            assert.equal(weather._cityCredit.clutter_text.ellipsize,context.Pango.EllipsizeMode.NONE);
            assert.equal(weather._selectorLabel.clutter_text.ellipsize,context.Pango.EllipsizeMode.END);
            assert.equal(weather._dashboardToggle.accessible_name,'Expand dashboard');
            assert.equal(weather._header.get_style(),'spacing: 6px;');
            assert.equal(timeLabel.get_style(),'padding-left: 2px;');
            assert.equal(timeLabel.style_class,'isle-cal-day-name isle-weather-city-time');
            assert.equal(timeLabel.text,'22:00');
            systemOffsetAt = () => 2;
            weather._tick();
            assert.equal(timeLabel.visible,false);
            systemOffsetAt = utcOffset;
            Format.setClockFormat('12h');
            supplement.simulated.now = clock + 60000;
            weather._tick();
            assert.equal(timeLabel.visible,true);
            assert.equal(timeLabel.text,'10:01 PM');
            Format.setClockFormat('24h');
            supplement.simulated.now = clock;
            weather._tick();
        }
        weather._dashboardToggle.clicked();
        assert.equal(weather._sky.icon, `weather-${icon}-symbolic`, name);
        assert.equal(weather._strip.children.length, 7, name);
        const hours = weather._weatherGraph.hours;
        assert.equal(hours.length, name === 'missing-hourly-data' ? 20 : 24, name);
        if (name === 'constant-temperature') assert.equal(span(hours), 0);
        if (name === 'narrow-range') assert.equal(span(hours), 2);
        if (name === 'wide-range') assert.equal(span(hours), 45);
        if (name === 'extreme-hot') assert.ok(Math.max(...temperatures(hours)) >= 55);
        if (name === 'extreme-cold') assert.ok(Math.min(...temperatures(hours)) <= -57);
        if (name === 'freezing-rain') assert.match(weather._weatherSummary.text, /^Freezing rain/);
        if (name === 'missing-pollen') assert.match(weather._pollenData.status,/Pollen forecast unavailable/);
        if (name === 'heavy-rain') {
            assert.deepEqual(Array.from(weather._pollenData.readings,({value})=>value),[1,7,16,2,0,4]);
            assert.equal(weather._pollenData.recent.species.length,0);
        }
        const precipitation = () => cellValue(dailyCells(weather)[2]);
        assert.equal(precipitation(),expectedTotals[0] === null ? '—' : `${expectedTotals[0]} mm`,name);
        if (name === 'missing-hourly-data' || name === 'heavy-rain') {
            for (const [day,total] of expectedTotals.entries()) {
                forecastButton(weather._strip.children[day]).clicked();
                assert.equal(precipitation(),total === null ? '—' : `${total} mm`,`${name}, day ${day + 1}`);
            }
            forecastButton(weather._strip.children[0]).clicked();
        }
        if (name === 'solar-dawn' || name === 'solar-dusk') {
            const {status,plot} = sunActors(weather);
            assert.equal(status.text,name === 'solar-dawn' ? 'Dawn' : 'Dusk');
            assert.equal(plot.trajectoryPosition.rising,name === 'solar-dawn');
            const geometric = plot.trajectoryPosition.elevation + astronomy.SUN_HORIZON;
            assert.ok(geometric > -12 && geometric < -6);
        }
        if (name === 'clear-day' || name === 'clear-night') {
            const {status, plot} = sunActors(weather);
            const marker = plot.trajectoryPosition;
            assert.equal(status.text,name === 'clear-day' ? 'Day' : 'Night');
            assert.match(status.style,name === 'clear-day' ? /rgb\(255,199,107\)/ : /rgb\(145,189,255\)/);
            assert.equal(marker.progress,((fixture.now % 86400) / 86400));
            const events = weather._events;
            const moon = moonActors(weather);
            const lunarMarker = moon.plot.trajectoryPosition;
            assert.deepEqual(lunarMarker,astronomy.lunarPosition(events.lunar,clock));
            assert.equal(moon.status.text,lunarMarker.aboveHorizon ? 'Above horizon' : 'Below horizon');
            const phase = astronomy.lunarPhase(clock);
            assert.equal(moon.illumination.text,`${(phase.fraction*100).toFixed(1)}% illuminated`);
            assert.equal(moon.phase.text,phase.name);
            let diskRepaints = 0;
            moon.disk.queue_repaint = () => diskRepaints++;
            supplement.simulated.now = clock + 60000;
            weather._tick();
            assert.equal(weather._events,events);
            assert.equal(moonActors(weather).card,moon.card);
            assert.equal(moonActors(weather).plot,moon.plot);
            assert.equal(moonActors(weather).disk,moon.disk);
            assert.equal(moonActors(weather).times,moon.times);
            assert.equal(diskRepaints,1);
            const nextPhase = astronomy.lunarPhase(clock+60000);
            assert.equal(moon.illumination.text,`${(nextPhase.fraction*100).toFixed(1)}% illuminated`);
            assert.equal(moon.phase.text,nextPhase.name);
            assert.ok(moon.plot.trajectoryPosition.progress > lunarMarker.progress);
            assert.equal(sunActors(weather).plot,plot);
            assert.ok(plot.trajectoryPosition.progress > marker.progress);
            supplement.simulated.now = clock;
            weather._tick();
        }
        if (name === 'midnight-crossing') {
            const timeLabel = weather._cityTimeLabel;
            assert.equal(timeLabel.visible,true);
            assert.equal(timeLabel.get_style(),null);
            assert.equal(weather._header.children[0].get_style(),'spacing: 8px;');
            assert.equal(timeLabel.style_class,weather._dateLabel.style_class);
            assert.equal(timeLabel.text,'22:00');
            systemOffsetAt = instant => instant < clock + 60000 ? 2 : 3;
            weather._tick();
            assert.equal(timeLabel.visible,false);
            assert.equal(timeLabel.text,'');
            supplement.simulated.now = clock + 60000;
            weather._tick();
            assert.equal(timeLabel.visible,true);
            assert.equal(timeLabel.text,'22:01');
            systemOffsetAt = utcOffset;
            supplement.simulated.now = clock;
            weather._tick();
            let shown = timeLabel.text;
            let writes = 0;
            Object.defineProperty(timeLabel,'text',{
                get: () => shown,
                set: value => {shown = value; writes++;},
            });
            supplement.simulated.now = clock + 30000;
            weather._tick();
            assert.equal(writes,0);
            supplement.simulated.now = clock + 60000;
            weather._tick();
            assert.equal(writes,1);
            assert.equal(weather._cityTimeLabel,timeLabel);
            assert.equal(timeLabel.text,'22:01');
            context.Format.setClockFormat('12h');
            weather.clockChanged();
            assert.equal(timeLabel.text,'10:01 PM');
            context.Format.setClockFormat('24h');
            supplement.simulated.now = clock;
            weather._tick();
            assert.equal(hours.at(-1).time, clock + 3600000);
            assert.equal(sunActors(weather).status.text,'Night');
            assert.equal(sunActors(weather).plot.trajectoryPosition.progress,22/24);
            assert.equal(moonActors(weather).plot.trajectoryPosition.progress,22/24);
            forecastButton(weather._strip.children[1]).clicked();
            assert.equal(timeLabel.visible,false);
            assert.equal(weather._weatherGraph.hours[0].time, clock + 7200000);
            assert.equal(weather._sky.icon, 'weather-overcast-symbolic');
            assert.equal(sunActors(weather).status.text.trim(),'');
            assert.equal(sunActors(weather).plot.trajectoryPosition,null);
            assert.equal(moonActors(weather).status.text.trim(),'');
            assert.equal(moonActors(weather).plot.trajectoryPosition,null);
            assert.equal(moonActors(weather).plot.accessible_name,'Lunar elevation across the selected city-local day');
            const tomorrow = weather._date;
            weather._dashboardToggle.clicked();
            assert.equal(weather._date,tomorrow);
            assert.equal(weather._dateLabel.text,'Forecast');
            assert.equal(weather._dateLabel.visible,true);
            assert.equal(timeLabel.visible,false);
            assert.equal(weather._weatherGraph.hours.length,24);
            assert.equal(weather._weatherGraph.hours[0].time,clock+7200000);
            assert.equal(weather._weatherGraph.hours.at(-1).time,clock+25*3600000);

            // Advance only the fixture's clock across city-local midnight.
            supplement.simulated.now = clock + 2.5*3600000;
            weather.clockChanged();
            assert.equal(weather._date,tomorrow);
            assert.equal(weather._dateLabel.text,'');
            assert.equal(weather._dateLabel.visible,false);
            assert.equal(timeLabel.text,'00:30');
            assert.equal(weather._weatherGraph.hours.length,10);
            assert.equal(weather._weatherGraph.hours[0].time,clock+3*3600000);
            weather._dashboardToggle.clicked();
            assert.equal(forecastButton(weather._strip.children[0]).checked,true);
            forecastButton(weather._strip.children[1]).clicked();
            weather._dashboardToggle.clicked();
            assert.equal(weather._dateLabel.text,'Forecast');
            assert.equal(weather._weatherGraph.hours[0].time,clock+26*3600000);
            weather._dashboardToggle.clicked();
            assert.equal(forecastButton(weather._strip.children[1]).checked,true);
            assert.equal(timeLabel.visible,false);
            assert.equal(sunActors(weather).status.text.trim(),'');
            assert.equal(sunActors(weather).plot.trajectoryPosition,null);
            assert.equal(moonActors(weather).status.text.trim(),'');
            assert.equal(moonActors(weather).plot.trajectoryPosition,null);
            forecastButton(weather._strip.children[0]).clicked();
            assert.equal(timeLabel.visible,true);
            assert.equal(timeLabel.text,'00:30');
            assert.equal(sunActors(weather).status.text,'Night');
            assert.equal(sunActors(weather).plot.trajectoryPosition.progress,.5/24);
            assert.equal(moonActors(weather).plot.trajectoryPosition.progress,.5/24);
            const followingDay = new Clock(tomorrow);
            followingDay.setDate(followingDay.getDate()+1);
            supplement.simulated.now = clock + 26*3600000;
            weather._tick();
            assert.equal(weather._date,+followingDay);
            assert.equal(forecastButton(weather._strip.children[0]).checked,true);
            assert.equal(timeLabel.text,'00:00');
            forecastButton(weather._strip.children[1]).clicked();
        }
        assert.equal(sunActors(weather).title.text,'Sun');
        assert.equal(moonActors(weather).title.text, 'Moon');
        weather._citySelector.clicked();
        weather._pickerList.children[1].clicked();
        assert.equal(weather._selectorLabel.text, 'Kolkata');
        assert.equal(supplement.forecastTime(), (fixture.now - 19800) * 1000);
        assert.equal(forecastButton(weather._strip.children[0]).checked,true);
        if (name === 'midnight-crossing') {
            assert.equal(weather._cityTimeLabel.visible,true);
            assert.equal(weather._cityTimeLabel.text,'22:00');
        }
        assert.equal(weather._pollenButton.visible,false);
        const selectedState = supplement.state('weather');
        weather.clockChanged();
        weather._metricButtons.get('Wind').clicked();
        weather._dashboardToggle.clicked();
        assert.equal(weather._cityTimeLabel.visible,true);
        assert.equal(supplement.state('weather'), selectedState);
        assert.equal(weather._weatherGraph.hours[0].time, supplement.forecastTime());
        if (name === 'midnight-crossing') {
            const today = weather._date;
            weather._dashboardToggle.clicked();
            forecastButton(weather._strip.children[1]).clicked();
            weather._dashboardToggle.clicked();
            assert.notEqual(weather._date,today);
            weather.active = false;
            weather.onDeactivate();
            weather.active = true;
            weather.onActivate();
            assert.equal(weather._dashboard,false);
            assert.equal(weather._date,today);
            assert.equal(weather._metric,'Wind');
            assert.equal(weather._weatherGraph.hours[0].time,supplement.forecastTime());
            weather._dashboardToggle.clicked();
            assert.equal(forecastButton(weather._strip.children[0]).checked,true);
        }
        deactivate(weather);
    }

    function checkUnavailable(status, loading) {
        const weather = activate();
        assert.equal(weather._message.text, status);
        assert.equal(weather._message.visible, true);
        weather._dashboardToggle.clicked();
        assert.equal(weather._cityName.text, status);
        assert.equal(weather._skeleton.visible, true);
        assert.equal(weather._scroll.visible, false);
        assert.equal(weather._cityTimeLabel.visible, false);
        assert.equal(Boolean(weather._pulse.timeline), loading);
        weather._chooseCity(target);
        weather.clockChanged();
        assert.equal(weather._cityName.text, status);
        deactivate(weather);
    }
    scenario = 'loading';
    checkUnavailable('Loading forecast…', true);
    scenario = 'provider-failure';
    checkUnavailable('Weather unavailable', false);
    assert.deepEqual(errors, []);

    scenario = 'clear-day';
    loadBytes = () => {throw Error('missing staged file');};
    checkUnavailable('Weather simulation unavailable', false);
    loadBytes = () => Buffer.from('{');
    checkUnavailable('Weather simulation unavailable', false);
    loadBytes = () => {
        const fixture = JSON.parse(readFixture(scenario));
        fixture.air.hourly.time = [];
        return Buffer.from(JSON.stringify(fixture));
    };
    checkUnavailable('Weather simulation unavailable', false);
    assert.equal(errors.length, 4); // normalization fails once for each selected city
    assert.match(errors[0], /missing staged file/);
    assert.match(errors.at(-1), /Invalid hourly response/);
    Weather.shellClient = shellClient;
    Soup.Session = Session;
    now = realNow;
}
console.log('PASS: Devkit Weather fixtures exercise both presentations and fail closed without requests, cache writes or refresh timers.');
