// SPDX-License-Identifier: GPL-3.0-or-later
// Weather overview and dashboard. GNOME supplies locations and units only.
import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import GWeather from 'gi://GWeather?version=4.0';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';
import Soup from 'gi://Soup?version=3.0';
import * as Theme from '../theme.js';
import {VERTICAL, px, onUiScale} from '../compat.js';
import * as WorldClocks from '../worldClocks.js';
import * as Format from '../format.js';
import {cityBounds} from '../cityWeather.js';
import {label} from '../widgets.js';
import {Page} from './page.js';
import * as Weather from '../weather.js';
import {WeatherGraph, ForecastMarkerLayout, forecastMarker, emptyForecastMarkers} from '../weatherGraph.js';
import {dayEvents, daylightDuration, lunarPhase, solarPosition, lunarPosition} from '../weatherAstronomy.js';
import * as Local from '../localSettings.js';
import {tint, weatherDetail, conditionReading, dashboardCardStyle, dashboardConditions, dashboardGraphStyle, forecastHeading, forecastPanelStyle, detailLabel, detailTile, detailPair, loadingDashboard, forecastRow, setForecastSelected, weatherDetails, astronomyTiles, pollenButton, renderPollen, dailyConditionsCard, renderDailyConditions, weatherCard, LoadingPulse} from '../weatherWidgets.js';

const civil = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const plusDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const sameCity = (a, b) => a === b || (!!a && !!b && a.location.equal(b.location));
const RANGE = 7; // Today plus six city-local calendar days; no pagination.
const OVERVIEW_RANGE = 5;
const OVERVIEW_METRIC_ICON_SIZE = 12;
const cleanDate = text => text.replace(/\s+/g, ' ').trim();
function localCityName(client) {
    try {
        const location=client?.info?.get_location?.();
        return location?.get_city_name?.()?.trim() || location?.get_name?.()?.trim() || 'Local weather';
    } catch (_) {return 'Local weather';}
}
// Unit conversion is presentation-only; the cache always holds SI weather data.
function temperatureUnit() {
    try {return GWeather.TemperatureUnit.to_real(GWeather.TemperatureUnit.DEFAULT);} catch (_) {return GWeather.TemperatureUnit.CENTIGRADE;}
}
function displayTemp(c,unit=temperatureUnit()) {
    return unit===GWeather.TemperatureUnit.FAHRENHEIT?c*9/5+32:unit===GWeather.TemperatureUnit.KELVIN?c+273.15:c;
}
function localSource(client) {
    try {
        const location=client?.info?.get_location?.();
        if(!coordinateKey(location))return null;
        const timezone=location.get_timezone();
        return {location,name:localCityName(client),timezone:timezone??GLib.TimeZone.new_local(),
            timezoneFallback:timezone==null};
    }catch(_){return null;}
}
function dayBounds(date,city){return cityBounds(date,city.timezone);}
function localDate(city,now=Date.now()){
    const d=GLib.DateTime.new_from_unix_utc(Math.floor(now/1000)).to_timezone(city.timezone);
    return new Date(d.get_year(),d.get_month()-1,d.get_day_of_month());
}
function civilKey(date){return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;}
// WMO codes mapped onto the existing native symbols and animated Sky actor.
function condition(code,daytime=true){
    let icon='weather-severe-alert',summary='Conditions unavailable';
    if(code===0){icon=daytime?'weather-clear':'weather-clear-night';summary='Clear sky';}
    else if(code===1||code===2){icon=daytime?'weather-few-clouds':'weather-few-clouds-night';summary=code===1?'Mainly clear':'Partly cloudy';}
    else if(code===3){icon='weather-overcast';summary='Overcast';}
    else if([45,48].includes(code)){icon='weather-fog';summary=code===48?'Rime fog':'Fog';}
    else if([51,53,55,56,57].includes(code)){icon='weather-showers-scattered';summary=code>=56?'Freezing drizzle':'Drizzle';}
    else if([61,63,65,66,67,80,81,82].includes(code)){icon='weather-showers';summary=code===66||code===67?'Freezing rain':code>=80?'Rain showers':'Rain';}
    else if([71,73,75,77,85,86].includes(code)){icon='weather-snow';summary=code>=85?'Snow showers':'Snow';}
    else if([95,96,99].includes(code)){icon='weather-storm';summary=code===95?'Thunderstorm':'Thunderstorm with hail';}
    return {icon:icon+'-symbolic',summary};
}
function modelSample(state,date,city,now=Date.now()){
    const bounds=dayBounds(date,city),today=now>=bounds[0]&&now<bounds[1];
    const current=state?.current;
    const rows=daySupplement(state?.rows,bounds).filter(r=>Number.isFinite(r.temperature_2m));
    if(today&&current&&Number.isFinite(current.temperature_2m)&&current.time>=bounds[0]&&current.time<bounds[1]&&Math.abs(current.time-now)<=2*3600000)return current;
    const target=today?now:bounds[2];
    return rows.reduce((a,b)=>!a||Math.abs(b.time-target)<Math.abs(a.time-target)?b:a,null);
}
function tempText(c,unit=temperatureUnit()){
    if(!Number.isFinite(c))return null;
    const suffix=unit===GWeather.TemperatureUnit.FAHRENHEIT?'°F':unit===GWeather.TemperatureUnit.KELVIN?' K':'°C';
    return `${Number(displayTemp(c,unit).toFixed(1))}${suffix}`;
}

function rangeGeometry(day,low,high) {
    if (![day.low,day.high,low,high].every(Number.isFinite)||high<low||day.high<day.low) return null;
    const span=Math.max(1,high-low);
    return {start:Math.max(0,Math.min(1,(day.low-low)/span)),end:Math.max(0,Math.min(1,(day.high-low)/span))};
}
function forecastHour(row, city, unit) {
    const value = displayTemp(row.temperature_2m, unit);
    const time = GLib.DateTime.new_from_unix_utc(Math.floor(row.time / 1000)).to_timezone(city.timezone);
    return {time:row.time, icon:condition(row.weather_code,row.is_day!==0).icon,
        temp:Math.round(value), value, celsius:row.temperature_2m, labelTime:Format.timeOfDay(time)};
}

function rollingHours(rows, city, now, unit) {
    const end = now + 10 * 3600000;
    return (rows ?? []).filter(row => row.time >= now && row.time < end &&
        Number.isFinite(row.temperature_2m))
        .map(row => forecastHour(row,city,unit));
}

export function forecastDays(state,city,now=new Date(),unit=temperatureUnit(),{overview=false,selectedDate=null}={}) {
    if(!state?.rows||!city)return [];
    const today=localDate(city,+now),days=[];
    for(let i=0;i<(overview ? OVERVIEW_RANGE : RANGE);i++){
        const date=plusDays(today,i),bounds=dayBounds(date,city);
        const rows=daySupplement(state.rows,bounds).filter(r=>Number.isFinite(r.temperature_2m));
        const main=modelSample(state,date,city,+now);
        if(!main)continue;
        const daily=state.daily?.[civilKey(date)];
        const temps=[main,...rows].map(r=>displayTemp(r.temperature_2m,unit));
        const high=Number.isFinite(daily?.temperature_2m_max)?displayTemp(daily.temperature_2m_max,unit):Math.max(...temps);
        const low=Number.isFinite(daily?.temperature_2m_min)?displayTemp(daily.temperature_2m_min,unit):Math.min(...temps);
        const weather=condition(main.weather_code,main.is_day!==0);
        const feels = Number.isFinite(main.apparent_temperature)?`${Math.round(displayTemp(main.apparent_temperature,unit))}°`:null;
        const wind = Number.isFinite(main.wind_speed_10m)?`${Number(main.wind_speed_10m.toFixed(1))} km/h`:null;
        const humidity = Number.isFinite(main.relative_humidity_2m)?`${Math.round(main.relative_humidity_2m)}%`:null;
        const bearing = overview ? null : windBearing(main)?.name;
        const details = [
            `${overview ? 'Feels like' : 'Feels'} ${feels??'—'}`,
            `Wind ${wind??'—'}`,
            `Humidity ${humidity??'—'}`,
        ];
        const readings = overview ? null : [
            ['Feels','Feels like',feels],
            ['Wind','Wind',wind && bearing ? `${wind} ${bearing}` : wind],
            ['Humidity','Humidity',humidity],
        ];
        let rain = null;
        if (i === 0 || +date === selectedDate) {
            // Each probability covers the hour ending at its timestamp.
            const hour = 3600000;
            const rainSample = i === 0
                ? state.rows.find(row => row.time > +now && row.time <= +now + hour)
                : main;
            const chance = rainSample?.precipitation_probability;
            if (Number.isFinite(chance)) {
                const period = [rainSample.time - hour, rainSample.time].map(time =>
                    GLib.DateTime.new_from_unix_utc(Math.floor(time / 1000)).to_timezone(city.timezone));
                const offsetChanges = period[0].get_utc_offset() !== period[1].get_utc_offset();
                const times = period.map(dt => Format.timeOfDay(dt) + (offsetChanges ? ` ${dt.format('%Z')}` : ''));
                rain = {chance: Math.round(chance), period: times.join('–')};
            }
        }
        // Overview only needs full-day samples for a selected future date.
        // Dashboard also includes earlier hours when viewing today.
        const fullDay = !overview || (i > 0 && +date === selectedDate);
        const hours=fullDay ? rows.map(row => forecastHour(row,city,unit)) : [];
        // Daily icon represents the daily weather code, not the current night.
        days.push({date,today:i===0,icon:condition(daily?.weather_code??main.weather_code,true).icon,
            day:{...weather,temp:Math.round(displayTemp(main.temperature_2m,unit)),high:Math.round(Math.max(high,low)),low:Math.round(Math.min(high,low)),details,hours,...(readings ? {readings} : {}),...(rain ? {rain} : {})}});
    }
    return days;
}


function windBearing(sample) {
    const degrees=sample?.wind_direction_10m;
    const compass=['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
    return Number.isFinite(degrees)?{degrees:degrees%360,name:compass[Math.round(degrees/22.5)%16]}:null;
}
const durationText=ms=>{const minutes=Math.round(ms/60000);return `${Math.floor(minutes/60)}h ${minutes%60}m`;};

// All advanced forecasts use one provider with two cached endpoints.
// At most two in-flight requests for the visible location; only active-page timers.
const SUPPLEMENT_TTL = 60*60000, RETRY_TTL = 5*60000;
const MAX_STALE = 6*60*60000, REQUEST_GAP = 15000, MANUAL_REQUEST_GAP = 3000, DAILY_REQUEST_CAP = 240;
function responseHeader(message,name) {try{return message.get_response_headers()?.get_one(name)??'';}catch(_){return '';}}
function retryDelay(message,now) {
    const header=responseHeader(message,'Retry-After').trim();
    if(!header)return 0;
    const ms=/^\d+$/.test(header)?Number(header)*1000:Date.parse(header)-now;
    return Number.isFinite(ms)?Math.max(0,ms):0;
}
function freshness(message,now) {
    const control=responseHeader(message,'Cache-Control');
    const match=control.match(/(?:^|,)\s*max-age=(\d+)/i);
    const expires=Date.parse(responseHeader(message,'Expires'))-now;
    return Math.max(SUPPLEMENT_TTL,match?Number(match[1])*1000:0,Number.isFinite(expires)?expires:0);
}
const POLLEN_FIELDS=['alder_pollen','birch_pollen','grass_pollen','mugwort_pollen','olive_pollen','ragweed_pollen'];
const CURRENT_FIELDS=['temperature_2m','apparent_temperature','relative_humidity_2m','weather_code','is_day','wind_speed_10m','wind_direction_10m','pressure_msl'];
const SUPPLEMENT_FIELDS = {weather:[...CURRENT_FIELDS,'dew_point_2m','visibility','wind_gusts_10m','precipitation_probability','precipitation','uv_index'], air:['european_aqi']};
const DAILY_FIELDS=['temperature_2m_max','temperature_2m_min','weather_code','sunrise','sunset','precipitation_sum'];
function pollenCoverage(key){if(!key)return false;const [lat,lon]=key.split(',').map(Number);return lat>=30&&lat<=72&&lon>=-25&&lon<=45;}
function supplementFields(key,kind){return kind==='air'&&pollenCoverage(key)?[...SUPPLEMENT_FIELDS.air,...POLLEN_FIELDS]:SUPPLEMENT_FIELDS[kind];}
// Concentration bands from the EEA CAMS pollen viewer. These classify
// readings, independently of whether a pollen season has started.
function pollenLevel(name,value) {
    if (!(value > 0)) return null;
    const lowerThresholds = name === 'grass' || name === 'ragweed';
    const [moderate,high] = lowerThresholds ? [3,50] : [10,100];
    return value >= high ? 2 : value >= moderate ? 1 : 0;
}

function pollenPeaks(rows) {
    return POLLEN_FIELDS.map(field => {
        const name = field.split('_')[0];
        const value = maxMetric(rows,field);
        return {name,value,level:pollenLevel(name,value)};
    });
}

const POLLEN_HISTORY_DAYS = 7;
function recentPollen(state,today,timezone) {
    const city = {timezone};
    const [start] = dayBounds(plusDays(today,-POLLEN_HISTORY_DAYS),city);
    const [end] = dayBounds(today,city);
    const recent = {};
    for (const field of POLLEN_FIELDS) {
        const previous = state?.recentPollen?.[field];
        if (previous >= start && previous < end) recent[field] = previous;
    }
    // Forecast rows from before Today are the only historical evidence.
    for (const row of daySupplement(state?.rows,[start,end])) {
        for (const field of POLLEN_FIELDS) {
            if (row[field] > 0 && row.time > (recent[field]??-Infinity))
                recent[field] = row.time;
        }
    }
    return recent;
}

function coordinateKey(location) {
    try {if(!location?.has_coords())return null;const [lat,lon]=location.get_coords();
        return Number.isFinite(lat)&&Number.isFinite(lon)&&Math.abs(lat)<=90&&Math.abs(lon)<=180?`${lat.toFixed(2)},${lon.toFixed(2)}`:null;
    }catch(_){return null;}
}
function numericMetric(field,n){
    if(typeof n!=='number'||!Number.isFinite(n))return null;
    if(['temperature_2m','apparent_temperature','dew_point_2m','temperature_2m_min','temperature_2m_max'].includes(field))return n>=-100&&n<=80?n:null;
    if(field==='pressure_msl')return n>=800&&n<=1100?n:null;
    if(field==='visibility')return n>=0&&n<=1000000?n:null;
    if(field==='weather_code')return Number.isInteger(n)&&n>=0&&n<=99?n:null;
    if(field==='is_day')return n===0||n===1?n:null;
    if(field==='wind_direction_10m')return n>=0&&n<=360?n:null;
    if(field==='precipitation_sum')return n>=0?n:null;
    const ceiling=field.includes('probability')||field==='relative_humidity_2m'?100:field==='uv_index'?30:field.endsWith('_pollen')?Infinity:1000;
    return n>=0&&n<=ceiling?n:null;
}
function epoch(n){return typeof n==='number'&&Number.isFinite(n)&&n>0&&n<4e9?n*1000:null;}
function parseSupplement(json,fields) {
    const hourly=json?.hourly,times=hourly?.time;
    if(!Array.isArray(times)||times.length>240||!times.length)throw Error('Invalid hourly response');
    const indexed=new Map();
    for(let i=0;i<times.length;i++){
        const time=epoch(times[i]);if(time===null)continue;
        const row={time};for(const field of fields)row[field]=numericMetric(field,hourly[field]?.[i]);
        indexed.set(time,row);
    }
    if(!indexed.size)throw Error('No valid forecast timestamps');
    return [...indexed.values()].sort((a,b)=>a.time-b.time);
}
function parseWeather(json){
    const rows=parseSupplement(json,SUPPLEMENT_FIELDS.weather);
    if(!rows.some(r=>Number.isFinite(r.temperature_2m)))throw Error('No valid temperature forecast');
    let current=null;
    if(epoch(json?.current?.time)!==null){
        current={time:epoch(json.current.time)};
        for(const f of CURRENT_FIELDS)current[f]=numericMetric(f,json.current[f]);
        // Current API does not offer dew point or visibility; use the nearest hourly forecast.
        const nearest=rows.reduce((a,b)=>!a||Math.abs(b.time-current.time)<Math.abs(a.time-current.time)?b:a,null);
        for(const f of ['dew_point_2m','visibility'])current[f]=nearest&&Math.abs(nearest.time-current.time)<=3600000?nearest[f]:null;
    }
    const daily=Object.create(null),d=json?.daily,offset=json?.utc_offset_seconds;
    if(Array.isArray(d?.time)&&d.time.length<=7&&Number.isFinite(offset)&&Math.abs(offset)<=86400){
        for(let i=0;i<d.time.length;i++){
            const time=epoch(d.time[i]);if(time===null)continue;
            // The provider applies its request-time UTC offset to daily boundaries.
            const key=new Date(time+offset*1000).toISOString().slice(0,10);
            const entry={};for(const f of DAILY_FIELDS)entry[f]=f==='sunrise'||f==='sunset'?epoch(d[f]?.[i]):numericMetric(f,d[f]?.[i]);
            daily[key]=entry;
        }
    }
    return {rows,current,daily};
}
function supplementURL(key,kind) {
    const [lat,lon]=key.split(',');
    const host=kind==='air'?'https://air-quality-api.open-meteo.com/v1/air-quality':'https://api.open-meteo.com/v1/forecast';
    const weather=kind==='weather'?`&current=${CURRENT_FIELDS.join(',')}&daily=${DAILY_FIELDS.join(',')}&temperature_unit=celsius&wind_speed_unit=kmh&precipitation_unit=mm`:'';
    return `${host}?latitude=${lat}&longitude=${lon}&hourly=${supplementFields(key,kind).join(',')}&timezone=auto&timeformat=unixtime&forecast_days=${kind==='air'?5:7}${weather}`;
}

function loadWeatherSimulation() {
    const scenario = GLib.getenv('ISLE_DEVKIT_WEATHER_SCENARIO');
    if (!scenario || GLib.getenv('ISLE_DEVKIT_PRIVATE') !== '1')
        return null;

    const simulation = {
        scenario,
        local: {
            name: 'Bucharest',
            country: 'Romania',
            timezone: GLib.TimeZone.new_offset(7200),
            location: {has_coords: () => true, get_coords: () => [44.43, 26.10]},
        },
    };
    try {
        const path = GLib.build_filenamev([GLib.get_user_data_dir(), 'isle-weather-fixture.json']);
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok)
            throw Error('Could not read staged fixture');
        const fixture = JSON.parse(new TextDecoder().decode(bytes));
        if (fixture?.scenario !== scenario)
            throw Error('Staged fixture does not match the selected scenario');
        simulation.fixture = fixture;
    } catch (error) {
        console.error(`Isle Weather simulation (${scenario}): ${error.message}`);
    }
    return simulation;
}

function simulatedForecast(fixture, key, timezone) {
    const {weather, air} = fixture;
    const time = epoch(fixture.now);
    if (time === null || weather?.utc_offset_seconds !== 0)
        throw Error('Expected a fixture clock and forecast timestamps in UTC');

    // The fixture's UTC calendar describes a fixed week of local wall times.
    // Shift the responses and the page's clock together into the selected city.
    const stamp = new Date(time);
    const date = new Date(stamp.getUTCFullYear(), stamp.getUTCMonth(), stamp.getUTCDate());
    const midnight = Date.UTC(stamp.getUTCFullYear(), stamp.getUTCMonth(), stamp.getUTCDate());
    const shift = (cityBounds(date, timezone)[0] - midnight) / 1000;
    const shiftTime = t => epoch(t) === null ? t : t + shift;
    const shiftTimes = times => times?.map(shiftTime);
    const shiftHourly = hourly => ({...hourly, time: shiftTimes(hourly?.time)});
    const daily = weather.daily;
    return {
        now: time + shift * 1000,
        weather: {fetched: time + shift * 1000, ...parseWeather({
            ...weather,
            utc_offset_seconds: -shift,
            current: weather.current ? {...weather.current, time: shiftTime(weather.current.time)} : undefined,
            hourly: shiftHourly(weather.hourly),
            daily: daily ? {...daily, time: shiftTimes(daily.time),
                sunrise: shiftTimes(daily.sunrise), sunset: shiftTimes(daily.sunset)} : undefined,
        })},
        air: {rows: parseSupplement({hourly: shiftHourly(air?.hourly)}, supplementFields(key, 'air'))},
    };
}

class SupplementCache {
    constructor(changed){
        this.changed=changed;this.cache=new Map();this.key=null;this.pending=new Map();this.session=null;this.next=new Map();this.blocked=new Map();this.requests=[];this.manual=new Set();
        this.simulation=loadWeatherSimulation();
        this.simulated=null;
    }
    select(key,manual=false){if(key!==this.key){this.stop();this.key=key;if(key&&manual)this.manual=new Set(Object.keys(SUPPLEMENT_FIELDS));} }
    stop(){this.key=null;this.simulated=null;this.manual.clear();const entries=[...this.pending.entries()];this.pending.clear();for(const [id,token] of entries){
        // A canceled HTTP request may already have reached the server.
        const old=this.cache.get(id);this.save(id,{...old,rows:old?.rows??null,until:Math.max(old?.until??0,Date.now()+60000)});token.cancel();
    }
        // No idle connection pool when the page closes or changes cities.
        this.session?.abort();this.session=null;
    }
    destroy(){this.stop();this.cache.clear();this.next.clear();this.blocked.clear();this.requests=[];this.changed=null;}
    forecastTime(){return this.simulated?.now??Date.now();}
    state(kind,now=Date.now()){
        if(this.simulation)return this.simulated?.[kind]??null;
        const entry=this.cache.get(`${this.key}:${kind}`);
        if(!entry)return null;
        return {...entry,rows:entry.rows&&now<=Math.max(entry.freshUntil??0,entry.fetched+MAX_STALE)?entry.rows:null,stale:!!entry.rows&&now>=(entry.freshUntil??0)};
    }
    // The latest applicable gate wins. Pending requests have no retry deadline.
    gate(kind,now=Date.now()){
        if(this.simulation)return {at:Infinity,reason:this.simulated?.reason??'pending'};
        const id=`${this.key}:${kind}`,entry=this.cache.get(id);
        if(this.pending.has(id))return {at:Infinity,reason:'pending'};
        let at=now,reason='ready';
        const add=(deadline,why)=>{if(deadline>at){at=deadline;reason=why;}};
        const next=this.next.get(kind)??0;
        add(this.manual.has(kind)?next-(REQUEST_GAP-MANUAL_REQUEST_GAP):next,'spacing');
        add(entry?.until??0,entry?.failures?'failure':entry?.rows&&entry.until<=(entry.freshUntil??0)?'fresh':'cooldown');
        add(this.blocked.get(kind)??0,'backoff');
        const recent=this.requests.filter(t=>now-t<86400000);
        if(recent.length>=DAILY_REQUEST_CAP)add(Math.min(...recent)+86400000,'budget');
        return {at,reason};
    }
    retryAt(now=Date.now()){
        if(!this.key||this.simulation)return Infinity;
        let at=Infinity;
        for(const kind of Object.keys(SUPPLEMENT_FIELDS)){
            const gate=this.gate(kind,now);
            // Fresh entries already have a normal minute refresh. Wake only for
            // blocked work, not for successful-cache expiry or pending HTTP.
            if(gate.reason!=='fresh'&&gate.at>now)at=Math.min(at,gate.at);
        }
        return at;
    }
    status(kind,now=Date.now()){
        const gate=this.gate(kind,now);
        if(this.simulation&&gate.reason==='failure')return 'Weather unavailable';
        if(gate.reason==='fixture-error')return 'Weather simulation unavailable';
        return ({pending:'Loading forecast…',spacing:'Waiting for request limit…',cooldown:'Waiting for retry cooldown…',failure:'Weather unavailable · retry scheduled',backoff:'Provider backoff · retry scheduled',budget:'Daily request limit reached'})[gate.reason]??'Waiting for forecast…';
    }
    ensure(key,now=Date.now(),manual=false,timezone=null){
        if(this.simulation){
            this.select(key);
            if(key&&(!this.simulated||timezone!==this.simulation.timezone)){
                this.simulation.timezone=timezone;
                this.simulate(key,timezone);
            }
            return;
        }
        this.select(key,manual);if(!key)return;
        this.requests=this.requests.filter(t=>now-t<86400000);
        for(const kind of Object.keys(SUPPLEMENT_FIELDS)){
            const id=`${key}:${kind}`;
            const entry=this.cache.get(id);
            // A cache hit must not leave manual intent behind for a future automatic refresh.
            if(entry?.rows&&now<(entry.freshUntil??0))this.manual.delete(kind);
            if(this.gate(kind,now).at>now)continue;
            this.manual.delete(kind);
            const token=new Gio.Cancellable();this.pending.set(id,token);this.next.set(kind,now+REQUEST_GAP);this.requests.push(now);
            try{
                this.session??=new Soup.Session({timeout:15,user_agent:'Isle Weather/10a (personal desktop extension)'});
                const message=Soup.Message.new('GET',supplementURL(key,kind));
                this.session.send_and_read_async(message,GLib.PRIORITY_DEFAULT,token,(session,result)=>{
                    let payload=null,status=0;
                    try{const bytes=session.send_and_read_finish(result);if(this.pending.get(id)!==token)return;status=message.get_status();if(status!==200||bytes.get_size()>250000)throw Error('Weather response unavailable');
                        const json=JSON.parse(new TextDecoder().decode(bytes.get_data()));
                        payload=kind==='weather'?parseWeather(json):{rows:parseSupplement(json,supplementFields(key,kind))};
                    }catch(_){try{status=message.get_status();}catch(_){}}
                    if(this.pending.get(id)!==token)return;
                    this.pending.delete(id);
                    const done=Date.now();
                    if (payload) {
                        const until=done+freshness(message,done);
                        if (kind==='air' && timezone != null && pollenCoverage(key))
                            payload.recentPollen = recentPollen(entry,localDate({timezone},done),timezone);
                        this.save(id,{...payload,fetched:done,freshUntil:until,until,failures:0});
                    }
                    else this.failure(id,kind,status,retryDelay(message,done),done);
                    if(this.key===key)this.changed?.();
                });
            }catch(_){this.pending.delete(id);this.failure(id,kind,0,0,now);}
        }
    }
    simulate(key,timezone){
        const {fixture,scenario}=this.simulation;
        this.simulated={reason:'fixture-error'};
        if(!fixture)return;
        try{
            switch(fixture.outcome){
            case 'loading':
                this.simulated={reason:'pending'};
                break;
            case 'provider-failure':
                this.simulated={reason:'failure'};
                break;
            case 'forecast':
                this.simulated={...simulatedForecast(fixture,key,timezone),reason:'fresh'};
                break;
            default:
                throw Error('Unknown fixture outcome');
            }
        }catch(error){
            console.error(`Isle Weather simulation (${scenario}): ${error.message}`);
        }
    }
    failure(id,kind,status,retry,now){
        const old=this.cache.get(id),failures=(old?.failures??0)+1;
        const delay=Math.max(retry,status===403?24*3600000:status===429?15*60000:status>=400&&status<500?6*3600000:Math.min(60*60000,RETRY_TTL*2**Math.min(4,failures-1)));
        // Throttling/refusal applies across cities, not just this coordinate.
        if(status===429||status===403||retry>0)this.blocked.set(kind,Math.max(this.blocked.get(kind)??0,now+delay));
        this.save(id,{...old,rows:old?.rows??null,fetched:old?.fetched??0,freshUntil:old?.freshUntil??0,until:now+delay,failures,status});
    }
    save(id,entry){this.cache.delete(id);this.cache.set(id,entry);
        while(this.cache.size>24)this.cache.delete(this.cache.keys().next().value);}
}
function daySupplement(rows,bounds){return (rows??[]).filter(r=>r.time>=bounds[0]&&r.time<bounds[1]);}
function maxMetric(rows,field){const values=rows.map(r=>r[field]).filter(Number.isFinite);return values.length?Math.max(...values):null;}
function weatherUpdateText(state, now, refreshing, unavailable) {
    if (!state?.rows || !Number.isFinite(state.fetched))
        return unavailable;
    const minutes = Math.floor(Math.max(0,now - state.fetched) / 60000);
    const hours = Math.floor(minutes / 60);
    const age = hours ? `${hours} h ago` : minutes ? `${minutes} min ago` : 'just now';
    return refreshing ? `Refreshing · updated ${age}` : state.stale ? `Cached · updated ${age}` : `Updated ${age}`;
}
function pickerStyle(blurred=false){
    const edge=Theme.edge();const alpha=edge?Math.max(.08,edge.top):.12;
    // Neutral glass fallback from the current Isle theme, not a green-black tint.
    const base=Theme.solid(), luminance=.2126*base[0]+.7152*base[1]+.0722*base[2];
    const rgb=base.map(v=>Math.round(Math.min(1,luminance+(v-luminance)*.15+.065)*255));
    return `padding: 5px; border-radius: 11px; background-color: ${blurred?`rgba(${rgb.join(',')},0.98)`:`rgb(${rgb.join(',')})`}; border: 1px solid rgba(255,255,255,${alpha});`;
}
const alternateMetrics={Wind:['wind_speed_10m','km/h','weather-windy-symbolic'],Humidity:['relative_humidity_2m','%','weather-fog-symbolic'],Rain:['precipitation_probability','%','weather-showers-symbolic']};
const plotHeight = pageHeight => pageHeight >= 620 ? 59 : 51;
// Request the existing preferred plot heights. The canvases yield space before the labels.
const graphPlotHeight = pageHeight => plotHeight(pageHeight) + 2;
// A common time coordinate for curve, bars and text. Missing samples are
// never interpolated across; the endpoints are the actual available hours.
function metricSeries(rows,field){
    const valid=rows.filter(r=>Number.isFinite(r.time)&&Number.isFinite(r[field]));
    if(!valid.length)return {rows:[],markers:[],start:0,end:0};
    const start=valid[0].time,end=valid.at(-1).time;
    const selected=new Set(Array.from({length:Math.min(6,valid.length)},(_,i)=>Math.round(i*(valid.length-1)/Math.max(1,Math.min(6,valid.length)-1))));
    return {rows:rows.filter(r=>r.time>=start&&r.time<=end),markers:[...selected].map(i=>valid[i]),start,end};
}
const metricFraction=(series,time)=>series.end>series.start?(time-series.start)/(series.end-series.start):.5;
const metricInset=width=>Math.min(px(38),width/4);
const metricX=(series,time,width)=>metricInset(width)+(width-2*metricInset(width))*metricFraction(series,time);
function alternatePlot(series,field,height){
    const area=new St.DrawingArea({style:dashboardGraphStyle(height),x_expand:true,y_expand:true});
    area.connect('repaint',a=>{const cr=a.get_context();try{const [w,h]=a.get_surface_size();if(w<2||h<2||!series.rows.length)return;
        const isRain=field==='precipitation_probability',max=field==='wind_speed_10m'?Math.max(1,maxMetric(series.rows,field)??0):100;
        const x=t=>metricX(series,t,w),bottom=h-px(3),y=v=>bottom-(h-px(8))*v/max;
        const left=metricInset(w),right=w-left;
        const color=field==='relative_humidity_2m'?[.52,.86,.91]:[.51,.77,1];
        for(const f of [.25,.5,.75]){tint(cr,1,1,1,.065);cr.setLineWidth(px(.7));cr.moveTo(left,h*f);cr.lineTo(right,h*f);cr.stroke();}
        cr.setLineCap(1);cr.setLineJoin(1);
        const groups=[];let current=[];
        for(const r of series.rows){if(!Number.isFinite(r[field])||(current.length&&r.time-current.at(-1).time>5400000)){if(current.length)groups.push(current);current=[];}if(Number.isFinite(r[field]))current.push(r);}if(current.length)groups.push(current);
        const trace=group=>{const first=group[0];cr.moveTo(x(first.time),y(first[field]));for(let i=1;i<group.length;i++){const p=group[i-1],q=group[i],mid=(x(p.time)+x(q.time))/2;cr.curveTo(mid,y(p[field]),mid,y(q[field]),x(q.time),y(q[field]));}};
        for(const group of groups){
            if(isRain){const step=series.end>series.start?(right-left)*3600000/(series.end-series.start):px(12);const bw=Math.max(1,Math.min(px(20),step*.65));for(const r of group){const v=r[field];if(v<=0)continue;const g=new Cairo.LinearGradient(0,y(v),0,bottom);g.addColorStopRGBA(0,...color,.95);g.addColorStopRGBA(1,...color,.20);cr.setSource(g);cr.rectangle(x(r.time)-bw/2,y(v),bw,bottom-y(v));cr.fill();}}
            else if(group.length>1){trace(group);cr.lineTo(x(group.at(-1).time),bottom);cr.lineTo(x(group[0].time),bottom);cr.closePath();const fill=new Cairo.LinearGradient(0,0,0,h);fill.addColorStopRGBA(0,...color,.24);fill.addColorStopRGBA(1,...color,.015);cr.setSource(fill);cr.fill();for(const [width,alpha] of [[6,.055],[3.5,.15],[1.8,.98]]){trace(group);tint(cr,...color,alpha);cr.setLineWidth(px(width));cr.stroke();}}
        }
        for(const r of series.markers){const cx=x(r.time),cy=y(r[field]);tint(cr,...color,.14);cr.setLineWidth(px(.7));cr.moveTo(cx,cy);cr.lineTo(cx,bottom);cr.stroke();tint(cr,...color,.14);cr.arc(cx,cy,px(4.5),0,2*Math.PI);cr.fill();tint(cr,...color,.98);cr.arc(cx,cy,px(2.2),0,2*Math.PI);cr.fill();}
    }finally{cr.$dispose();}});return area;
}
function metricAnnotations(series, field, unit, city) {
    const strip = new St.Widget({style_class: 'isle-weather-graph-strip',
        layout_manager: new ForecastMarkerLayout(), x_expand: true});
    if (!series.markers.length) {
        emptyForecastMarkers(strip, 'Forecast unavailable');
        return strip;
    }
    for (const row of series.markers) {
        const dt = GLib.DateTime.new_from_unix_utc(Math.floor(row.time / 1000));
        const time = Format.timeOfDay(city ? dt.to_timezone(city.timezone) : dt.to_local());
        const value = `${Math.round(row[field])}${unit === '%' ? '%' : ''}`;
        strip.add_child(forecastMarker(row, value, time));
    }
    return strip;
}
export const WeatherPage = GObject.registerClass(class WeatherPage extends Page {
    _init(daemon, settings, {height}) {
        super._init(daemon, {style_class: 'isle-page isle-calendar-roomy', layout_manager: new Clutter.BinLayout(), height});
        this.name = 'weather';
        this._regularHeight = height;
        this._large = false;
        this._dashboard = false;
        this._settings = settings;
        this._selectedCity=null;
        this._worldSettings=WorldClocks.shellSettings();
        this._cities=WorldClocks.readCities(this._worldSettings).filter(c=>coordinateKey(c.location));
        const worldChanged=this._worldSettings?.connect('changed::locations',()=>{
            this._cities=WorldClocks.readCities(this._worldSettings).filter(c=>coordinateKey(c.location));
            if(this.active)this._sync();
        });
        this._date = null;
        this._sourceCity = undefined;
        this._metric='Temperature';
        this._pulse=new LoadingPulse(this);
        this.connect('notify::mapped',()=>this._syncLoadingPulse());
        const animationSettings=St.Settings.get();
        const animationSignal=animationSettings.connect('notify::enable-animations',()=>{
            if (this.active)
                this._render();
        });
        this._supplement=new SupplementCache(()=>{if(this.active)this._sync();});
        this._overviewTint = new St.DrawingArea({x_expand:true,y_expand:true,visible:false});
        this._overviewTint.connect('repaint', area => {
            const [,height] = area.get_surface_size();
            if (!height || !this._overviewTintColor)
                return;
            const [r,g,b,alpha] = this._overviewTintColor;
            const cr = area.get_context();
            try {
                const gradient = new Cairo.LinearGradient(0,0,0,height);
                for (const [offset, strength] of [[0,0],[0.08,0.16],[0.3,1],[0.65,0.82],[1,0]])
                    gradient.addColorStopRGBA(offset,r,g,b,alpha * strength);
                cr.setSource(gradient);
                cr.paint();
            } finally {
                cr.$dispose();
            }
        });
        this.add_child(this._overviewTint);
        const root = this._root = new St.BoxLayout({...VERTICAL, x_expand:true, y_expand:true});
        this.add_child(root);
        const header = this._header = new St.BoxLayout({style:'spacing: 6px;', y_align:Clutter.ActorAlign.CENTER});
        const selectorContent = new St.BoxLayout({style:'spacing: 8px;',y_align:Clutter.ActorAlign.CENTER});
        this._selectorLabel = label('Local weather','isle-cal-day-name',{y_align:Clutter.ActorAlign.CENTER});
        selectorContent.add_child(this._selectorLabel);
        selectorContent.add_child(new St.Icon({icon_name:'pan-down-symbolic',icon_size:14,y_align:Clutter.ActorAlign.CENTER}));
        this._citySelector = new St.Button({style_class:'isle-cal-today',child:selectorContent,can_focus:true,accessible_name:'Choose weather location'});
        this._citySelector.connect('clicked',()=>{
            if (this._pickingPollen) this._closePicker();
            this._pickingCity=!this._pickingCity;
            this._sync();
        });
        this._selectorLabel.clutter_text.ellipsize=Pango.EllipsizeMode.END;
        this._citySelector.set_style('border-radius: 9px; padding: 4px 9px;');
        header.add_child(this._citySelector);
        this._citySelectorHost = header;
        const dateGroup = new St.BoxLayout({style:'spacing: 6px;',x_expand:true,y_align:Clutter.ActorAlign.CENTER});
        this._dateLabel = label('', 'isle-cal-day-name',{x_align:Clutter.ActorAlign.START});
        this._dateLabel.clutter_text.ellipsize=Pango.EllipsizeMode.END;
        dateGroup.add_child(this._dateLabel);
        this._cityTimeLabel = label('', 'isle-cal-day-name isle-weather-city-time',{visible:false});
        this._cityTimeLabel.clutter_text.ellipsize=Pango.EllipsizeMode.NONE;
        dateGroup.add_child(this._cityTimeLabel);
        header.add_child(dateGroup);
        this._dashboardToggle = new St.Button({style_class:'isle-cal-today',can_focus:true});
        this._dashboardToggle.connect('clicked', () => this._setDashboard(!this._dashboard));
        this._expandContent = new St.BoxLayout({style:'spacing: 6px;'});
        this._expandContent.add_child(label('Expand dashboard',''));
        this._expandContent.add_child(new St.Icon({icon_name:'view-fullscreen-symbolic',icon_size:14,
            y_align:Clutter.ActorAlign.CENTER}));
        header.add_child(this._dashboardToggle);
        root.add_child(header);
        // Keep the dropdown within Isle's own actor tree: no global modal grab,
        // external popup or pointer-leave interaction with the island.
        this._content = new St.Widget({layout_manager:new Clutter.BinLayout(),x_expand:true,y_expand:true});
        root.add_child(this._content);
        this._message = label('', 'isle-cal-city-weather-status',{x_align:Clutter.ActorAlign.CENTER,y_align:Clutter.ActorAlign.CENTER,visible:false});
        this._content.add_child(this._message);
        this._emptyCard = detailTile(null,true);
        this._emptyCard.y_align = Clutter.ActorAlign.START;
        this._emptyCard.visible = false;
        this._content.add_child(this._emptyCard);
        const card = this._buildWeather();
        // Clutter maps parents before their children. The icon must be mapped
        // before starting its implicit transitions.
        this._sky._icon.connect('notify::mapped', () => this._syncSkyAnimation());
        // Fill the viewport and scroll both columns together when they overflow.
        this._body = new St.BoxLayout({x_expand:true,y_expand:true,style:'spacing: 8px;'});
        this._main = new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 5px;'});
        this._sidebar = new St.BoxLayout({...VERTICAL,y_expand:true,x_expand:false,visible:false,style:forecastPanelStyle});
        this._sideColumn=new St.BoxLayout({...VERTICAL,x_expand:false,style:'spacing: 6px;'});
        this._body.add_child(this._main);this._body.add_child(this._sideColumn);this._sideColumn.add_child(this._sidebar);
        this._main.add_child(card);
        this._scroll = new St.ScrollView({style_class:'isle-weather-dashboard-scroll', hscrollbar_policy:St.PolicyType.NEVER,
            vscrollbar_policy:St.PolicyType.AUTOMATIC,x_expand:true,y_expand:true,visible:false});
        const scrollContent = new St.BoxLayout({...VERTICAL,x_expand:true});
        scrollContent.add_child(this._body);
        this._scroll.set_child(scrollContent);
        this._watchDashboardScroll(this._scroll);
        this._content.add_child(this._scroll);
        this._rainTooltipLayer = new St.Widget({layout_manager: new Clutter.FixedLayout(),
            x_expand: true, y_expand: true, reactive: false});
        this._rainTooltip = label('', 'isle-weather-rain-tooltip', {visible: false, reactive: false});
        this._rainTooltip.clutter_text.line_wrap = true;
        this._rainTooltip.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        this._rainTooltipLayer.add_child(this._rainTooltip);
        this._content.add_child(this._rainTooltipLayer);
        // A single Isle-styled surface, not a PopupMenu nested in a ScrollView.
        // Its short list is a natural-height box; only long lists get a viewport.
        this._picker = new St.BoxLayout({...VERTICAL,reactive:true,visible:false,
            x_align:Clutter.ActorAlign.START,y_align:Clutter.ActorAlign.START,
            style:pickerStyle()});
        this._pickerLayer = new St.Widget({layout_manager:new Clutter.FixedLayout(),x_expand:true,y_expand:true,
            x_align:Clutter.ActorAlign.FILL,y_align:Clutter.ActorAlign.FILL,reactive:false,visible:false});
        // Same separation as Isle's island: a dedicated BMS backdrop below
        // the foreground. Register before attaching, not on the first click.
        this._pickerFrame=new St.Widget({layout_manager:new Clutter.BinLayout(),x_align:Clutter.ActorAlign.START,y_align:Clutter.ActorAlign.START});
        this._pickerBlur=new St.Widget({reactive:false,visible:false,x_align:Clutter.ActorAlign.FILL,y_align:Clutter.ActorAlign.FILL,style:'border-radius: 11px;'});
        this._pickerBlur.connect('notify::style-class',()=>this._syncPickerStyle());
        this._pickerFrame.add_child(this._pickerBlur);
        this._pickerFrame.add_child(this._picker);
        this._pickerFrame.set_position(0,0);
        this._syncPickerStyle();
        this._pickerLayer.add_child(this._pickerFrame);
        this.connect('style-changed',()=>this._syncPickerStyle());
        const bmsSignal=this._settings.connect?.('changed::local-bms',()=>this._syncPickerStyle());
        this._content.add_child(this._pickerLayer);
        root.connect('captured-event',(_actor,event)=>{
            if(this._picker.visible&&event.type()===Clutter.EventType.BUTTON_PRESS){
                let source=event.get_source?.();
                if(!source&&typeof global!=='undefined'){
                    const [x,y]=event.get_coords();
                    source=global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE,x,y);
                }
                const trigger = this._pickingPollen ? this._pollenButton : this._citySelector;
                if(source&&!this._picker.contains(source)&&!trigger.contains(source))this._closePicker();
            }
            return Clutter.EVENT_PROPAGATE;
        });
        const escape=(_actor,event)=>{
            if (this._picker.visible && event.get_key_symbol()===Clutter.KEY_Escape) {
                const trigger = this._pickingPollen ? this._pollenButton : this._citySelector;
                this._closePicker();
                trigger.grab_key_focus();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        };
        this._picker.connect('key-press-event',escape);
        this._citySelector.connect('key-press-event',escape);
        // Attribution is right aligned in both the card and the overview header.
        this._cityCredit.x_expand = true;
        this._cityCredit.x_align = Clutter.ActorAlign.END;
        this._cityCredit.set_style('color: rgba(255,255,255,0.64);');
        this._dashboardHero = dashboardConditions();
        this._weatherGraph.y_expand = true;
        this._weatherGraph._plot.y_expand = true;
        this._weatherGraph.set_style('spacing: 0px;');
        this._stripHeader = forecastHeading();
        this._stripHeader.visible = false;
        this._sidebar.add_child(this._stripHeader);
        this._strip = new St.BoxLayout({...VERTICAL,style:'spacing: 2px;',x_expand:true,visible:false});
        this._sidebar.add_child(this._strip);
        // The weather card and the lower cards share the main column's spare height.
        this._detailPair=detailPair();
        this._detailPair.y_expand=true;
        this._detailPair.visible=false;
        this._main.add_child(this._detailPair);
        this._detailLeft=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 5px;'});
        this._detailPair.add_child(this._detailLeft);
        this._detailsHost=new St.Widget({layout_manager:new Clutter.BinLayout(),x_expand:true,y_expand:true});
        this._detailLeft.add_child(this._detailsHost);
        this._astroHost=detailTile(null,true);
        this._detailPair.add_child(this._astroHost);
        this._metricSelector=new St.BoxLayout({style_class:'isle-segmented',style:'spacing: 1px;',x_expand:true});
        this._metricButtons=new Map();
        for(const name of ['Temperature','Wind','Humidity','Rain']){
            const b=new St.Button({style_class:'isle-segment',label:name==='Wind'?'Wind · km/h':name==='Rain'?'Rain chance':name,can_focus:true,checked:name===this._metric,x_expand:true,style:'padding: 3px 6px;'});
            b.connect('clicked',()=>{this._metric=name;this._sync();const adjustment=this._scroll.vadjustment;if(adjustment)adjustment.value=adjustment.lower;});this._metricButtons.set(name,b);this._metricSelector.add_child(b);
        }
        // Keep the native temperature graph; alternate views occupy its slot.
        card.insert_child_above(this._metricSelector,this._weatherTop);
        this._alternate=new St.BoxLayout({...VERTICAL,x_expand:true,y_expand:true,style:'spacing: 0px;',visible:false});
        card.insert_child_above(this._alternate,this._weatherGraph);
        this._pollenButton = pollenButton(()=>this._togglePollenPicker());
        this._pollenButton.connect('key-press-event',escape);
        this._dailyConditions = dailyConditionsCard(this._pollenButton);
        this._supplementTile = this._dailyConditions.tile;
        this._detailLeft.add_child(this._supplementTile);
        this._overviewHero = new St.BoxLayout({x_expand:true,y_expand:true,style_class:'isle-weather-overview-hero'});
        this._overviewConditions = new St.BoxLayout({style:'spacing: 6px;'});
        card.add_child(this._overviewHero);
        this._placePresentation();
        this._applyCardSize();
        onUiScale(this,()=>this._applyCardSize(),{now:false});
        const weatherKeys=['local-atmosphere','local-intensity','local-graph','local-weather-animation'];
        const weatherSignals=weatherKeys.map(k=>this._settings.connect?.(`changed::${k}`,()=>{
            if(this.active){this._shownWeather=null;this._sync();}
        })).filter(Boolean);
        this.connect('destroy',()=>{
            this._shownWeather=null;
            this._sky.stop();
            this._pulse?.stop(false);this._pulse=null;
            animationSettings.disconnect(animationSignal);
            if(bmsSignal)this._settings.disconnect(bmsSignal);
            this.cancel('weather-eligibility');
            this._supplement.destroy();
            this._disconnectLocation();
            weatherSignals.forEach(id=>this._settings.disconnect(id));
            if(worldChanged)this._worldSettings.disconnect(worldChanged);
        });
    }
    _placePresentation() {
        const dashboard = this._dashboard;
        const card = this._weatherView;
        this._shownWeather = this._stripKey = null;
        this._rainTooltip.hide();
        if (this._sky.playing)
            this._sky.stop();
        this.set_style(dashboard ? null : 'padding: 0;');
        if (dashboard)
            this._overviewTint.hide();
        // In the compact header, let the city name ellipsize first.
        this._cityCredit.clutter_text.ellipsize = dashboard ? Pango.EllipsizeMode.END : Pango.EllipsizeMode.NONE;
        const hero = this._dashboardHero;
        const leavingDashboard = this._weatherTop.contains(hero.view);
        const conditions = dashboard ? this._overviewConditions : leavingDashboard ? hero.current : this._weatherTop;
        if (leavingDashboard)
            hero.illustration.set_child(null);
        else
            conditions.remove_child(this._sky);
        conditions.remove_child(this._weatherNow);
        for (const [actor, parent] of [
            [this._weatherTop, dashboard ? this._overviewHero : card],
            [this._weatherGraph, dashboard ? this._overviewHero : card],
            [this._strip, dashboard ? card : this._sidebar],
            [this._cityCredit, dashboard ? this._header : this._cityInfo],
            [this._weatherSummary, dashboard ? this._weatherTop : this._weatherNow],
        ])
            parent.remove_child(actor);

        if (dashboard) {
            this._weatherTop.remove_child(this._overviewConditions);
            this._weatherTop.remove_child(this._weatherDetails);
            hero.illustration.set_child(this._sky);
            hero.current.add_child(this._weatherNow);
            hero.readings.add_child(this._weatherDetails);
            this._weatherTop.add_child(hero.view);
            this._weatherNow.add_child(this._weatherSummary);
            card.insert_child_at_index(this._weatherTop, card.get_children().indexOf(this._metricSelector));
            card.insert_child_at_index(this._weatherGraph, card.get_children().indexOf(this._alternate));
            this._sidebar.add_child(this._strip);
            this._cityInfo.add_child(this._cityCredit);
        } else {
            if (leavingDashboard) {
                this._weatherTop.remove_child(hero.view);
                hero.readings.remove_child(this._weatherDetails);
                this._weatherTop.add_child(this._weatherDetails);
            }
            this._overviewConditions.add_child(this._sky);
            this._overviewConditions.add_child(this._weatherNow);
            this._weatherTop.insert_child_at_index(this._overviewConditions,0);
            this._weatherTop.insert_child_at_index(this._weatherSummary,1);
            this._overviewHero.add_child(this._weatherTop);
            this._overviewHero.add_child(this._weatherGraph);
            card.add_child(this._strip);
            this._header.insert_child_at_index(this._cityCredit, this._header.get_children().indexOf(this._dashboardToggle));
        }
        this._strip.layout_manager.orientation = dashboard ? Clutter.Orientation.VERTICAL : Clutter.Orientation.HORIZONTAL;
        this._strip.layout_manager.homogeneous = !dashboard;
        this._strip.y_expand = dashboard;
        this._strip.set_style(dashboard ? 'spacing: 0;' :
            'spacing: 4px; padding-top: 5px; border-top: 1px solid rgba(255,255,255,0.12);');
        this._weatherTop.layout_manager.orientation = dashboard ? Clutter.Orientation.HORIZONTAL : Clutter.Orientation.VERTICAL;
        this._weatherTop.set_style(dashboard ? 'spacing: 0; padding: 0;' : null);
        this._weatherTop.x_expand = dashboard;
        this._weatherDetails.set_style(dashboard ? 'spacing: 1px;' : null);
        this._weatherNow.x_expand = dashboard;
        // Keep the sky's expanding layers from growing the Dashboard summary.
        this._weatherTop.y_expand = !dashboard;
        this._weatherTop.y_align = dashboard ? Clutter.ActorAlign.FILL : Clutter.ActorAlign.CENTER;
        this._weatherGraph.y_align = Clutter.ActorAlign.FILL;
        this._weatherGraph.overview = !dashboard;
        card.y_expand = true;
        // Keep the content inset while letting the Overview tint span the full page.
        this._root.set_style(dashboard ? 'spacing: 6px;' : 'spacing: 2px; padding: 6px 20px 0;');
        this._citySelector.x_align = dashboard ? Clutter.ActorAlign.START : Clutter.ActorAlign.FILL;
        this._selectorLabel.x_expand = dashboard;
        this._citySelector.set_style(dashboard ? 'border-radius: 9px; padding: 3px 8px;' : 'border-radius: 9px; padding: 4px 9px;');
        this._placeCitySelector(dashboard ? this._cityIdentity : this._header);
        this._overviewHero.visible = !dashboard;
        this._metricSelector.visible = dashboard;
        this._dashboardToggle.accessible_name = dashboard ? 'Collapse dashboard' : 'Expand dashboard';
        if (dashboard)
            this._dashboardToggle.label = 'Collapse dashboard';
        else {
            this._dashboardToggle.label = null;
            this._dashboardToggle.set_child(this._expandContent);
        }
    }

    _placeCitySelector(host) {
        if (host === this._citySelectorHost) return;
        this._citySelectorHost.remove_child(this._citySelector);
        host.insert_child_at_index(this._citySelector,0);
        this._citySelectorHost = host;
    }

    _placeDashboardIdentity(host) {
        if (host === this._cityBarHost) return;
        if (this._pickingCity) this._closePicker();
        this._cityBarHost.remove_child(this._cityBar);
        host.insert_child_at_index(this._cityBar,0);
        this._cityBarHost = host;
    }

    _setDashboard(dashboard) {
        if (dashboard === this._dashboard)
            return;
        this._closePicker();
        this._pickerSources = null;
        this._dashboard = dashboard;
        this._placePresentation();
        this.pageHeight = dashboard ? (this._large ? 620 : 580) : this._regularHeight;
        const adjustment = this._scroll.vadjustment;
        if (adjustment)
            adjustment.value = adjustment.lower;
        this.emit('width-changed');
        this.emit('height-changed');
    }

    setSizePreset(height, large) {
        this._regularHeight = height;
        this._large = large;
        this.pageHeight = this._dashboard ? (large ? 620 : 580) : height;
    }

    _buildSkeleton(){
        const {view,card,plot,sidebar,bars,sky}=loadingDashboard(graphPlotHeight(this.pageHeight));
        this._skeleton=view;this._skeletonCard=card;this._skeletonPlot=plot;this._skeletonSidebar=sidebar;this._skeletonBars=bars;this._skeletonSky=sky;
        this._content.insert_child_above(view,this._scroll);
        this._watchDashboardScroll(view);
        this._applyCardSize();
    }

    _watchDashboardScroll(view) {
        view.vadjustment.connectObject('notify::value',()=>{
            if (view.visible && this._dashboard && (this._pickingCity || this._pickingPollen))
                this._closePicker();
        },this);
    }
    _buildWeather() {
        const card=weatherCard(new WeatherGraph(),this._localGraph);
        for(const [name,actor] of Object.entries(card))this[`_${name}`]=actor;
        this._cityBarHost = card.weatherView;
        return card.weatherView;
    }

    _addRainReading({chance, period}) {
        const text = `Rain ${chance}%`;
        const row = weatherDetail(text, true, OVERVIEW_METRIC_ICON_SIZE);
        this._attachWeatherTooltip(row, period, `${text} · ${period}`);
        this._weatherDetails.add_child(row);
    }

    _attachWeatherTooltip(row, text, accessibleName) {
        row.reactive = row.track_hover = row.can_focus = true;
        row.accessible_name = accessibleName;
        const tooltip = this._rainTooltip;
        const layer = this._rainTooltipLayer;
        const sync = () => {
            if (!this.active || this._picker.visible || !(row.hover || row.has_key_focus())) {
                if (this._tooltipOwner === row) {
                    this._tooltipOwner = null;
                    tooltip.hide();
                }
                return;
            }
            const [stageX, stageY] = row.get_transformed_position();
            const [ok, x, y] = layer.transform_stage_point(stageX, stageY);
            if (!ok) {
                tooltip.hide();
                return;
            }
            this._tooltipOwner = row;
            tooltip.text = text;
            tooltip.set_size(-1,-1);
            const [, naturalWidth] = tooltip.get_preferred_width(-1);
            const width = Math.min(naturalWidth,layer.width);
            tooltip.set_size(width,-1);
            const [, height] = tooltip.get_preferred_height(width);
            const beside = x + row.width + px(6);
            const fitsBeside = beside + width <= layer.width;
            const left = fitsBeside ? beside : x;
            const top = fitsBeside ? y + (row.height - height) / 2 : y + row.height + px(4);
            tooltip.set_position(
                Math.max(0, Math.min(left, layer.width - width)),
                Math.max(0, Math.min(top, layer.height - height)));
            tooltip.show();
        };
        row.connect('destroy', () => {
            if (this._tooltipOwner === row) {
                this._tooltipOwner = null;
                tooltip.hide();
            }
        });
        row.connect('notify::hover', sync);
        row.connect('key-focus-in', sync);
        row.connect('key-focus-out', sync);
        row.connect('key-press-event', (_actor, event) => {
            if (tooltip.visible && event.get_key_symbol() === Clutter.KEY_Escape) {
                tooltip.hide();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    _renderWeatherDay(day, city) {
        const sky = Weather.skyOf(day.icon);
        const atmosphere = this._settings.get_boolean('local-atmosphere');
        let classes = this._dashboard ? 'isle-cal-weather-view isle-weather-dashboard' : 'isle-cal-weather-view';
        if (atmosphere)
            classes += this._dashboard ? ` isle-weather-atmosphere isle-weather-sky-${sky}` : ` isle-weather-sky-${sky}`;
        if (!this._dashboard)
            classes += this._large ? ' isle-weather-overview isle-weather-overview-large' : ' isle-weather-overview';
        if (this._weatherView.style_class !== classes) this._weatherView.style_class = classes;
        const intensity = atmosphere ? this._settings.get_int('local-intensity') : 0;
        const style = this._dashboard ? (atmosphere ? Local.weatherGradient(sky,intensity) : '') +
            ` ${dashboardCardStyle}` : null;
        if (this._weatherView.get_style() !== style) this._weatherView.set_style(style);
        if (!this._dashboard) {
            const color = Local.weatherSurfaceTint(sky,intensity);
            this._overviewTint.visible = color[3] > 0;
            if (this._overviewTint.visible && !color.every((value,i) => value === this._overviewTintColor?.[i])) {
                this._overviewTintColor = color;
                this._overviewTint.queue_repaint();
            }
        }
        Local.setWeatherIllustration(this._sky, day.icon, atmosphere, this._settings.get_boolean('local-weather-animation'));
        // Redraw only when normalized data or display settings change.
        const shown = JSON.stringify([day, city?.name, Format.uses12Hour(), atmosphere, this._large]);
        if (shown !== this._shownWeather) {
            this._shownWeather = shown;
            this._weatherBig.text = `${day.temp}°`;
            this._weatherSummary.text = [day.summary, `↑${day.high}° ↓${day.low}°`].filter(Boolean).join('  ·  ');
            this._weatherDetails.destroy_all_children();
            this._rainTooltip.hide();
            if (this._dashboard) {
                for (const reading of day.readings)
                    this._weatherDetails.add_child(conditionReading(...reading));
                const rain = conditionReading('Rain','Hourly rain chance',day.rain ? `${day.rain.chance}%` : null);
                if (day.rain)
                    this._attachWeatherTooltip(rain,day.rain.period,`Hourly rain chance ${day.rain.chance}% · ${day.rain.period}`);
                this._weatherDetails.add_child(rain);
            } else {
                for (const text of day.details)
                    this._weatherDetails.add_child(weatherDetail(text,true,OVERVIEW_METRIC_ICON_SIZE));
                if (day.rain)
                    this._addRainReading(day.rain);
            }
            this._weatherHours.destroy_all_children();
            this._weatherGraph.setHours(day.hours);
            const fallback = this._dashboard && !this._localGraph;
            const step = Math.max(1, Math.ceil(day.hours.length / 7));
            for (const hour of fallback ? day.hours.filter((_hour, i) => i % step === 0) : []) {
                const cell = new St.BoxLayout({...VERTICAL, style_class: 'isle-cal-weather-hour', x_expand: true});
                cell.add_child(label(hour.labelTime ?? Format.timeOfDay(GLib.DateTime.new_from_unix_local(hour.time / 1000)),
                    'isle-cal-weather-hour-time', {x_align: Clutter.ActorAlign.CENTER}));
                cell.add_child(new St.Icon({icon_name: hour.icon, style_class: 'isle-cal-weather-hour-icon',
                    x_align: Clutter.ActorAlign.CENTER}));
                cell.add_child(label(`${hour.temp}°`, 'isle-cal-weather-hour-temp', {x_align: Clutter.ActorAlign.CENTER}));
                this._weatherHours.add_child(cell);
            }
        }
        this._syncSkyAnimation();
    }

    _syncSkyAnimation() {
        const play = this.active && this._shownWeather && this._sky._icon.mapped &&
            this._settings.get_boolean('local-weather-animation') && St.Settings.get().enable_animations;
        if (play && !this._sky.playing)
            this._sky.play();
        else if (!play && this._sky.playing)
            this._sky.stop();
    }

    get preferredWidth() { return this._dashboard ? px(this._large ? 860 : 720) : null; }
    get _localGraph() {return this._settings.get_boolean('local-atmosphere') && this._settings.get_boolean('local-graph');}
    _sources() {return [null, ...this._cities];}
    // The existing island refreshTheme walk invokes this on theme/tint changes.
    syncTheme(){this._syncPickerStyle();}
    _syncPickerStyle() {
        if(this._stylingPicker||!this._pickerBlur)return;
        this._stylingPicker=true;
        try{
            const eligible=this._settings.get_boolean('local-bms')&&!!Theme.blur?.();
            for(const cls of ['bms-popup-blur-target','bms-redraw-blur-instant']){
                if(eligible&&!this._pickerBlur.has_style_class_name(cls))this._pickerBlur.add_style_class_name(cls);
                else if(!eligible&&this._pickerBlur.has_style_class_name(cls))this._pickerBlur.remove_style_class_name(cls);
            }
            this._pickerBlur.visible=eligible&&!!this._picker.visible;
            const active=this._pickerBlur.visible&&this._pickerBlur.has_style_class_name('bms-popup-blurred');
            const style=pickerStyle(active);if(this._picker.get_style()!==style)this._picker.set_style(style);
        }finally{this._stylingPicker=false;}
    }
    _closePicker() {
        this._pickingCity=false;
        this._pickingPollen=false;
        if (this._pollenButton) this._pollenButton.checked = false;
        this._picker.hide();this._pickerLayer.hide();this._syncPickerStyle();
    }
    _buildPicker(sources, city) {
        this._pickerFrame.set_position(0,0);
        this._picker.destroy_all_children();
        const list=this._pickerList=new St.BoxLayout({...VERTICAL,style:'spacing: 2px;',x_expand:true});
        const rows=[];
        for(const source of sources){
            const selected=sameCity(source,city);
            const name=source?.name??this._supplement.simulation?.local.name??localCityName(Weather.shellClient());
            const content=new St.BoxLayout({style:'spacing: 8px;',x_expand:true,y_align:Clutter.ActorAlign.CENTER});
            const mark=new St.Icon({icon_name:'object-select-symbolic',icon_size:14,opacity:selected?255:0,y_align:Clutter.ActorAlign.CENTER});
            content.add_child(mark);
            const title=label(name,'isle-cal-world-city',{x_expand:true,x_align:Clutter.ActorAlign.START});
            title.clutter_text.ellipsize=Pango.EllipsizeMode.END;
            content.add_child(title);
            const button=new St.Button({style_class:'isle-tab',child:content,x_expand:true,can_focus:true,accessible_name:name+(selected?', selected':''),checked:selected,style:'padding: 5px 8px; border-radius: 7px;'});
            button.connect('clicked',()=>{this._chooseCity(source);this._citySelector.grab_key_focus();});
            list.add_child(button);rows.push(button);
        }
        // Attach before measuring: St resolves text and theme sizes in its tree.
        this._picker.add_child(list);
        const overviewLimit = px(this.pageHeight - 48);
        const many = this._dashboard ? sources.length > 6 : list.get_preferred_height(-1)[1] > overviewLimit;
        if(many){
            const height=rows.slice(0,6).reduce((sum,row)=>sum+Math.ceil(row.get_preferred_height(-1)[1]),0)+px(12);
            this._scrollPicker(list,Math.min(height,this._dashboard ? px(this.pageHeight-64) : overviewLimit));
        }
        // Measure the actual label widths, not the number of rows times a guessed height.
        const natural=Math.ceil(list.get_preferred_width(-1)[1])+px(many?28:12);
        const width=Math.max(px(180),Math.min(px(300),natural));
        this._picker.set_size(width,-1);
        this._pickerFrame.set_size(width,-1);
    }

    _scrollPicker(content,height) {
        this._picker.remove_child(content);
        const scroll = new St.ScrollView({hscrollbar_policy:St.PolicyType.NEVER,
            vscrollbar_policy:St.PolicyType.AUTOMATIC,x_expand:true});
        scroll.set_child(content);
        scroll.set_height(height);
        this._picker.add_child(scroll);
        return scroll;
    }
    _togglePollenPicker() {
        const wasOpen = this._pickingPollen;
        this._closePicker();
        if (wasOpen || !this._pollenData) return;
        this._rainTooltip.hide();
        this._pickingPollen = this._pollenButton.checked = true;
        this._picker.show();
        this._pickerLayer.show();
        this._syncPickerStyle();
        this._buildPollenPicker();
    }

    _buildPollenPicker() {
        this._pickerSources = null;
        this._picker.destroy_all_children();
        const content = new St.BoxLayout({...VERTICAL,x_expand:true});
        this._picker.add_child(content);
        renderPollen(content,this._pollenData);
        const viewportWidth = this._content.width || px(300);
        const node = this._picker.get_theme_node();
        const minimumWidth = content.get_preferred_width(-1)[0] + node.get_horizontal_padding();
        const width = Math.min(viewportWidth,Math.max(px(300),Math.ceil(minimumWidth)));
        this._picker.set_size(width,-1);
        this._pickerFrame.set_size(width,-1);
        const viewportHeight = this._content.height;
        if (viewportHeight > 0 && this._picker.get_preferred_height(width)[1] > viewportHeight) {
            const availableHeight = Math.floor(viewportHeight - node.get_vertical_padding());
            const scroll = this._scrollPicker(content,Math.max(1,availableHeight));
            scroll.can_focus = true;
            scroll.accessible_name = 'Pollen forecast';
            scroll.connect('key-press-event',(_actor,event)=>{
                const adjustment = scroll.vadjustment;
                const {lower,upper,page_size:page,step_increment:step,value} = adjustment;
                let next;
                switch (event.get_key_symbol()) {
                case Clutter.KEY_Up: next = value - step; break;
                case Clutter.KEY_Down: next = value + step; break;
                case Clutter.KEY_Page_Up: next = value - page; break;
                case Clutter.KEY_Page_Down: next = value + page; break;
                case Clutter.KEY_Home: next = lower; break;
                case Clutter.KEY_End: next = upper - page; break;
                default: return Clutter.EVENT_PROPAGATE;
                }
                adjustment.value = Math.max(lower,Math.min(upper - page,next));
                return Clutter.EVENT_STOP;
            });
            scroll.grab_key_focus();
        }
        this._positionPicker(this._pollenButton,width,true);
    }

    _positionPicker(anchor,width,alignEnd=false) {
        const [stageX,stageY] = anchor.get_transformed_position?.() ?? [0,0];
        // The overlay fills the content box, which already has an allocation
        // when the hidden picker layer is first shown.
        const [ok,x,y] = this._content.transform_stage_point?.(stageX,stageY) ?? [false,0,0];
        if (!ok) return;
        const [,height] = this._picker.get_preferred_height(width);
        const below = y + anchor.height + px(4);
        const left = alignEnd ? x+anchor.width-width : x;
        const top = below+height<=this._content.height ? below : y-height-px(4);
        this._pickerFrame.set_position(
            Math.max(0,Math.min(left,this._content.width-width)),
            Math.max(0,Math.min(top,this._content.height-height)));
    }

    _chooseCity(city) {
        this._closePicker();
        this._selectedCity=city;
        this._sync(true);
    }
    _pick(date) {
        if (this._picker.visible)
            this._closePicker();
        this._date = date.getTime();
        this._render();
    }
    _tick() {
        if (!this.active) return;
        this._sync();
        if(!this._supplement.simulation)
            this.later('weather-refresh',60000,()=>this._tick());
    }
    _disconnectLocation(){
        if(this._locationSignal)this._locationClient.disconnect(this._locationSignal);
        this._locationSignal=0;this._locationClient=null;
    }
    onActivate() {
        this._date = null;
        this._setDashboard(false);
        this._disconnectLocation();
        this._locationClient=this._supplement.simulation?null:Weather.shellClient();
        this._locationSignal=this._locationClient?.connect?.('changed',()=>{if(this.active)this._sync();})??0;
        this._tick();
    }
    onDeactivate() {
        this._rainTooltip.hide();
        this._pulse.stop();
        this.cancel('weather-eligibility');
        this._disconnectLocation();
        this._closePicker();
        this._sky.stop();
        this._supplement.stop();
    }
    _applyCardSize() {
        if (!this._weatherGraph) return;
        if (!this._dashboard) {
            this._sky.set_style(null);
            this._weatherGraph._plot?.set_style(null);
            return;
        }
        const large = this._large;
        const height = graphPlotHeight(this.pageHeight);
        const sky = large ? 70 : 64;
        this._sidebar.set_style(forecastPanelStyle);
        this._sidebar.width=px(large?220:192);
        this._sideColumn.width=this._sidebar.width;
        if(this._skeletonSidebar){
            this._skeletonSidebar.width=this._sidebar.width;
            this._skeletonSky.set_size(px(sky),px(sky));
            this._skeletonPlot.set_style(`${dashboardGraphStyle(height)} border-radius: 8px; background-color: rgba(255,255,255,0.08);`);
        }
        this._sidebar.x_expand=false;
        this._sidebar.x_align=Clutter.ActorAlign.END;
        this._sky.set_style(`width: ${sky}px; height: ${sky}px;`);
        // Temperature and alternate metrics request the same drawing height.
        this._weatherGraph._plot?.set_style(dashboardGraphStyle(height));
        this._alternateKey=null;
    }
    onPageHeight() {
        this._applyCardSize();
        if (this._dashboard && (this._pickingCity || this._pickingPollen))
            this._closePicker();
        else if (this._pickingCity)
            this._buildPicker(this._sources(),this._selectedCity);
        if (this.active)
            this._render();
    }
    clockChanged() {if(this.active){this._shownWeather=null;this._sync();}}
    _syncExtra(state,city,date) {
        const now=this._supplement.forecastTime();
        const bounds=cityBounds(date,city.timezone,12);
        const location=city.location;
        let coords=null,eventKey=null;
        try {
            if(location?.has_coords()){
                coords=location.get_coords();
                eventKey=JSON.stringify([coords,bounds[0],bounds[1]]);
            }
        }catch(_){}
        if(eventKey!==this._eventKey){this._eventKey=eventKey;this._events=eventKey?dayEvents(coords,bounds):null;}
        const time=t=>{
            if(t===null||t===undefined)return '—';
            const dt=GLib.DateTime.new_from_unix_utc(Math.round(t/1000));
            return Format.timeOfDay(city?dt.to_timezone(city.timezone):dt.to_local());
        };
        const daily=state.daily?.[civilKey(date)];
        const nativeTime=t=>Number.isFinite(t)&&t>=bounds[0]&&t<bounds[1]?t:null;
        const nativeRise=nativeTime(daily?.sunrise),nativeSet=nativeTime(daily?.sunset);
        const {sun,moon,solar,lunar}=this._events??{};
        const rise=nativeRise??sun?.rise, set=nativeSet??sun?.set;
        const daylight=daylightDuration(bounds,rise,set,solar);
        const phase=lunarPhase(now>=bounds[0]&&now<bounds[1]?now:bounds[2]);
        const eventText=(value,known)=>value===null||value===undefined?(known?'No event':'—'):time(value);
        const sunRows=[eventText(rise,!!sun),eventText(set,!!sun)];
        const moonRows=[eventText(moon?.rise,!!moon),eventText(moon?.set,!!moon)];
        const sunTitle='Sun'+(nativeRise!==null&&nativeSet!==null?'':' · approx.');
        const key=JSON.stringify([sunTitle,sunRows,moonRows,daylight,eventKey]);
        if(key!==this._extraKey){
            this._extraKey=key;this._astroHost.destroy_all_children();
            const daylightText=daylight===null?'Daylight unavailable':`${durationText(daylight)} daylight`;
            const [sunTile,moonTile]=astronomyTiles({sunTitle,sunRows,moonRows,solar,lunar,phase,daylightText});
            this._sunTile=sunTile;
            this._moonTile=moonTile;
            this._astroHost.add_child(sunTile);
            this._astroHost.add_child(moonTile);
        }
        this._sunTile.setSolarPosition(solarPosition(solar,now));
        this._moonTile.setLunarPosition(lunarPosition(lunar,now));
        this._moonTile.setLunarPhase(phase);
    }
    _syncSupplement(city,date) {
        const key=coordinateKey(city.location);
        const bounds=city?cityBounds(date,city.timezone):[+civil(date),+plusDays(date,1)];
        const weatherState=this._supplement.state('weather'),airState=this._supplement.state('air');
        const weather=daySupplement(weatherState?.rows,bounds);
        const air=daySupplement(airState?.rows,bounds);
        const {pressure_msl:pressure,dew_point_2m:dewPoint,visibility} = modelSample(weatherState,date,city,this._supplement.forecastTime()) ?? {};
        const pressureText=Number.isFinite(pressure)?`${Math.round(pressure)} hPa`:null;
        const dew=tempText(dewPoint);
        const visText=Number.isFinite(visibility)?`${Number((visibility/1000).toFixed(1))} km`:null;
        const uv=maxMetric(weather,'uv_index');
        const attachTooltip=(...args)=>this._attachWeatherTooltip(...args);
        const detailsKey=JSON.stringify([key,+date,pressureText,dew,visText,uv,!!weatherState?.stale]);
        if (detailsKey!==this._detailsKey) {
            this._detailsKey=detailsKey;
            this._detailsHost.destroy_all_children();
            this._detailsHost.add_child(weatherDetails({pressureText,dew,visText,uv,stale:weatherState?.stale},null,attachTooltip));
        }
        const gust=maxMetric(weather,'wind_gusts_10m');
        const rain=maxMetric(weather,'precipitation_probability');
        const amount=weatherState?.daily?.[civilKey(date)]?.precipitation_sum??null;
        const aqi=maxMetric(air,'european_aqi');
        const airGate=this._supplement.gate('air');
        const loading=!airState?.rows&&['pending','spacing','cooldown','ready'].includes(airGate.reason);
        const stale=!!(weatherState?.stale&&weather.length||airState?.stale&&air.length);
        const signature=JSON.stringify([key,+date,gust,rain,amount,aqi,stale,loading]);
        if(signature!==this._supplementKey){
            this._pulse.stop();
            this._supplementKey=signature;
            this._aqiBar=renderDailyConditions(this._dailyConditions,{gust,rain,amount,aqi,stale,loading},null,attachTooltip);
        }
        this._syncPollen(city,key,date,airState,air,loading,airGate.reason);
        this._syncLoadingPulse();
        for(const [name,b] of this._metricButtons)b.checked=name===this._metric;
        const other=this._metric!=='Temperature';this._alternate.visible=other;
        this._weatherGraph.visible=!other&&this._localGraph;this._weatherHours.visible=!other&&!this._localGraph;
        // Give the lower cards the surplus when Temperature uses hourly tiles.
        this._weatherView.y_expand = !this._weatherHours.visible;
        if(!other)return;
        const [field,unit]=alternateMetrics[this._metric];
        // All metrics show the full selected city-local day, including today.
        const series=metricSeries(weather,field);
        const plotKey=JSON.stringify([key,+date,this._metric,this.pageHeight,series.rows]);if(plotKey===this._alternateKey)return;
        this._alternateKey=plotKey;this._alternate.destroy_all_children();
        const height=graphPlotHeight(this.pageHeight);
        this._alternate.add_child(alternatePlot(series,field,height));
        const markers=metricAnnotations(series,field,unit,city);
        this._alternate.add_child(markers);
    }
    _syncPollen(city,key,date,state,air,loading,reason) {
        this._pollenButton.visible = pollenCoverage(key);
        if (!this._pollenButton.visible) {
            if (this._pickingPollen) this._closePicker();
            this._pollenData = null;
            return;
        }

        const today = localDate(city,this._supplement.forecastTime());
        const inRange = +date >= +today && +date < +plusDays(today,4);
        const readings = pollenPeaks(inRange ? air : []);
        const available = readings.filter(({value})=>value !== null);
        const strongest = Math.max(-1,...available.map(r=>r.level??-1));
        const level = strongest < 0 ? null : strongest;
        const history = recentPollen(state,today,city.timezone);
        const species = Object.keys(history).map(field=>field.split('_')[0]);
        const recent = {days:POLLEN_HISTORY_DAYS, species};
        const airStatus = {pending:'Loading pollen forecast…',budget:'Daily request limit reached',backoff:'Provider backoff'};
        const availability = !inRange ? 'Forecast unavailable for this date' :
            !available.length ? airStatus[reason] ?? (loading ? 'Waiting for pollen forecast…' : 'Pollen forecast unavailable') :
            level === null ? `No pollen forecast in ${available.length} of ${readings.length} types` :
            `Daily peaks · ${available.length} of ${readings.length} types available`;
        const calendar = GLib.DateTime.new_local(date.getFullYear(),date.getMonth()+1,date.getDate(),12,0,0);
        const status = `${cleanDate(calendar.format('%b %e'))} · ${availability}${state?.stale&&available.length ? ' · cached' : ''}`;
        const data = {readings,status,recent};
        const signature = JSON.stringify(data);
        if (signature === this._pollenSignature && this._pollenData) return;
        this._pollenSignature = signature;
        this._pollenData = data;
        this._pollenButton.update(level,availability);
        if (this._pickingPollen)
            this._buildPollenPicker();
    }

    _syncLoadingPulse(){
        if(!this._pulse)return;
        const active=this.active&&this.mapped&&St.Settings.get().enable_animations;
        if (!this._dashboard) {
            this._pulse.sync([], false);
            return;
        }
        const loading=this._skeleton?.visible&&['pending','spacing','cooldown','ready'].includes(this._supplement?.gate('weather').reason);
        const bars=loading?this._skeletonBars:this._scroll?.visible?[this._aqiBar].filter(Boolean):[];
        this._pulse.sync(bars??[],active);
    }
    _scheduleEligibility(){
        this.cancel('weather-eligibility');
        if(!this.active)return;
        const now=Date.now(),at=this._supplement.retryAt(now);
        // The minute tick handles distant deadlines, avoiding an extra long timer.
        // Each sync replaces the one short wake-up; no polling or countdown.
        if(Number.isFinite(at)&&at-now<=60000)
            this.later('weather-eligibility',Math.max(1,Math.ceil(at-now)),()=>{if(this.active)this._sync();});
    }
    _sync(manual=false) {
        const fixtureCity=this._supplement.simulation?.local;
        const locationClient=fixtureCity?null:Weather.shellClient();
        const city=this._cities.find(c=>sameCity(c,this._selectedCity))??null;
        this._selectedCity=city;
        const source=city??fixtureCity??localSource(locationClient);
        const key=coordinateKey(source?.location);
        if (key!==this._sourceKey || !sameCity(city,this._sourceCity)) {this._date=null;this._stripKey=null;this._shownWeather=null;this._sourceCity=city;this._sourceKey=key;this._eventKey=undefined;this._events=null;}
        const sources=this._sources();
        const localName=fixtureCity?.name??localCityName(locationClient);
        this._selectorLabel.text=city?.name??localName;
        this._citySelector.reactive=sources.length>1;
        this._citySelector.can_focus=sources.length>1;
        const country = source?.country ?? source?.location?.get_country_name?.() ?? '';
        if (this._cityCountry.text !== country) this._cityCountry.text = country;
        this._cityCountry.visible = !!country;
        this._picker.visible=(!!this._pickingCity&&sources.length>1)||!!this._pickingPollen;
        this._pickerLayer.visible=this._picker.visible;
        if (this._pickingCity&&this._picker.visible){
            this._syncPickerStyle();
            if(this._pickerLocalName!==localName||!this._pickerSources||this._pickerSources.length!==sources.length||sources.some((s,i)=>!sameCity(s,this._pickerSources[i]))||!sameCity(city,this._pickerSelected)){
                this._pickerSources=sources;this._pickerSelected=city;this._pickerLocalName=localName;
                this._buildPicker(sources,city);
            }
        }else if (!this._pickingPollen) {this._pickingCity=false;this._syncPickerStyle();}
        // No GWeather forecast, refresh or city-cache calls. Select only the
        // current location; even when loading, start the Open-Meteo request.
        if(this.active)this._supplement.ensure(key,Date.now(),manual,source?.timezone);
        else if(this._supplement.key!==key)this._supplement.select(key);
        this._scheduleEligibility();
        this._renderSource = source;
        this._render();
        if (this._dashboard && this._pickingCity)
            this._positionPicker(this._citySelector,this._picker.width);
    }

    _render() {
        const source = this._renderSource;
        const dashboard = this._dashboard;
        const state = this._supplement.state('weather');
        const available = !!source && !!this._sourceKey;
        const now = new Date(this._supplement.forecastTime());
        const unit = temperatureUnit();
        const days = available ? forecastDays(state,source,now,unit,{overview:!dashboard,selectedDate:this._date}) : [];
        const selected = days.find(d=>+d.date===this._date) ?? days.find(d=>d.today) ?? (dashboard ? days[0] : null);
        this._date = selected ? +selected.date : null;
        if (dashboard && selected)
            this._dateLabel.text = cleanDate(GLib.DateTime.new_local(selected.date.getFullYear(),selected.date.getMonth()+1,selected.date.getDate(),12,0,0).format('%A, %e %B'));
        else
            this._dateLabel.text = selected && !selected.today ? 'Forecast' : '';
        this._dateLabel.visible = dashboard || !!this._dateLabel.text;
        let cityTime = '';
        if (selected?.today && source.timezone != null && !source.timezoneFallback) {
            const instant = GLib.DateTime.new_from_unix_utc(Math.floor(+now / 1000));
            const there = instant.to_timezone(source.timezone);
            if (there.get_utc_offset() !== instant.to_local().get_utc_offset())
                cityTime = `·\u2002${Format.timeOfDay(there)}`;
        }
        if (this._cityTimeLabel.text !== cityTime)
            this._cityTimeLabel.text = cityTime;
        this._cityTimeLabel.visible = !!cityTime;
        this._scroll.visible=!!selected;this._weatherView.visible=!!selected;
        if(dashboard&&available&&!selected&&!this._skeleton)this._buildSkeleton();
        if(this._skeleton)this._skeleton.visible=dashboard&&available&&!selected;
        this._message.visible=!available||(!dashboard&&!selected);
        const status=available?this._supplement.status('weather'):'Set a location in GNOME Weather or choose a World Clock city';
        this._message.text=status;
        this._emptyCard.visible=dashboard&&!available;
        if (dashboard)
            this._placeDashboardIdentity(selected ? this._weatherView : available ? this._skeletonCard : this._emptyCard);
        this._cityBar.visible=dashboard;
        const update = dashboard&&available
            ? weatherUpdateText(selected ? state : null,+now,this._supplement.gate('weather').reason==='pending',status)
            : '';
        if (this._cityName.text !== update) this._cityName.text = update;
        this._cityUpdate.visible=!!this._cityName.text;
        this._cityCredit.text='Data: Open-Meteo · CAMS ENSEMBLE';
        this._cityCredit.visible=dashboard ? available : !!selected;
        this._sideColumn.visible=this._sidebar.visible=this._stripHeader.visible=this._detailPair.visible=dashboard&&!!selected;
        // Keep the five-day Overview strip hidden at the regular page height.
        this._strip.visible=dashboard&&!!selected;
        if (!selected && this._pickingPollen)
            this._closePicker();
        if (!selected || this._picker.visible)
            this._rainTooltip.hide();
        if(!selected){
            this._overviewTint.hide();
            this._syncLoadingPulse();this._sky.stop();this._shownWeather=null;return;
        }
        this._cityStatus.visible=false;this._weatherTop.visible=true;
        if (!dashboard) {
            this._alternate.visible=false;
            this._weatherHours.visible=false;
            this._weatherGraph.visible=true;
        }
        const day = !dashboard && selected.today
            ? {...selected.day, hours:rollingHours(state?.rows,source,+now,unit)}
            : selected.day;
        this._renderWeatherDay(day,source);
        if (this._sky._icon) {
            const iconSize = this._sky._localArt ? (this._large ? 64 : 56) : (this._large ? 48 : 44);
            const iconStyle = dashboard ? `icon-size: ${iconSize}px;` : '';
            if (this._sky._icon.get_style() !== iconStyle) this._sky._icon.set_style(iconStyle);
        }
        if (dashboard) {
            this._syncExtra(state,source,selected.date);
            this._syncSupplement(source,selected.date);
        } else {
            this._syncLoadingPulse();
        }
        const colorful = this._settings.get_boolean('local-atmosphere');
        const compactSize = dashboard ? 0 : this._large ? 33 : 28;
        const stripKey=JSON.stringify([colorful,compactSize,days.map(d=>[+d.date,d.icon,d.day.summary,d.day.high,d.day.low,d.today])]);
        if (stripKey !== this._stripKey) {
            this._stripKey=stripKey;this._strip.destroy_all_children();
            const low=dashboard ? Math.min(...days.map(d=>d.day.low).filter(Number.isFinite)) : null;
            const high=dashboard ? Math.max(...days.map(d=>d.day.high).filter(Number.isFinite)) : null;
            for(const [i,item] of days.entries()){
                const calendar = GLib.DateTime.new_local(item.date.getFullYear(),item.date.getMonth()+1,item.date.getDate(),12,0,0);
                const title = item.today ? 'Today' : cleanDate(calendar.format(dashboard ? '%a' : '%a %e'));
                const geometry = dashboard ? rangeGeometry(item.day,low,high) : null;
                const row = dashboard ? {...item,calendarDate:cleanDate(calendar.format('%b %e'))} : item;
                this._strip.add_child(forecastRow(row,title,item===selected,colorful,geometry,()=>this._pick(item.date),null,compactSize,dashboard&&i>0,dashboard&&days[i-1]===selected));
            }
        } else {
            this._strip.get_children().forEach((entry,i) => {
                const row = entry.forecastButton ?? entry;
                const checked = days[i] === selected;
                const previousSelected = dashboard && days[i-1] === selected;
                const dividerOpacity = checked || previousSelected ? 0 : 255;
                if (row.checked !== checked || (row.forecastDivider && row.forecastDivider.opacity !== dividerOpacity))
                    setForecastSelected(row,checked,compactSize,previousSelected);
            });
        }
    }
});
