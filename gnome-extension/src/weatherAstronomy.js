// SPDX-License-Identifier: GPL-3.0-or-later

// Low-precision, offline orbital approximation (degrees, sea-level horizon).
// Orbital elements and perturbation terms: Paul Schlyter,
// https://stjarnhimlen.se/comp/ppcomp.html (independent implementation).
// Not a nautical ephemeris: refraction and terrain can shift actual rise/set.
const RAD = Math.PI / 180;
const sin = a => Math.sin(a * RAD), cos = a => Math.cos(a * RAD);
const atan2 = (y,x) => Math.atan2(y,x) / RAD;
const asin = x => Math.asin(Math.max(-1,Math.min(1,x))) / RAD;
const wrap = x => ((x % 360) + 360) % 360;
const SUN_HORIZON = -.833; // Sea-level sunrise/sunset threshold in degrees.
const HORIZON_STEP = 10 * 60000;
function orbitalPosition(time, moon) {
    const d = time/86400000 + 2440587.5 - 2451543.5;
    const ms = wrap(356.0470 + 0.9856002585*d), ws = 282.9404 + 4.70935e-5*d;
    const ls = wrap(ms+ws), ob = 23.4393 - 3.563e-7*d;
    let lambda, beta = 0, distance = 60.3;
    if (!moon) {
        lambda = ls + 1.915*sin(ms) + 0.020*sin(2*ms);
    } else {
        const n = wrap(125.1228-0.0529538083*d), w = wrap(318.0634+0.1643573223*d);
        const m = wrap(115.3654+13.0649929509*d), i = 5.1454, e = .0549;
        const E = m + (e/RAD)*sin(m)*(1+e*cos(m));
        const x = 60.2666*(cos(E)-e), y = 60.2666*Math.sqrt(1-e*e)*sin(E);
        const v = atan2(y,x), r = Math.hypot(x,y), u = v+w;
        lambda = atan2(r*(sin(n)*cos(u)+cos(n)*sin(u)*cos(i)),r*(cos(n)*cos(u)-sin(n)*sin(u)*cos(i)));
        beta = asin(sin(u)*sin(i));
        const lm=wrap(n+w+m), D=lm-ls, F=lm-n;
        lambda += -1.274*sin(m-2*D)+.658*sin(2*D)-.186*sin(ms)-.059*sin(2*m-2*D)
            -.057*sin(m-2*D+ms)+.053*sin(m+2*D)+.046*sin(2*D-ms)+.041*sin(m-ms)
            -.035*sin(D)-.031*sin(m+ms)-.015*sin(2*F-2*D)+.011*sin(m-4*D);
        beta += -.173*sin(F-2*D)-.055*sin(m-F-2*D)-.046*sin(m+F-2*D)+.033*sin(F+2*D)+.017*sin(2*m+F);
        distance = r-.58*cos(m-2*D)-.46*cos(2*D);
    }
    return {lambda,beta,distance,ob};
}
function horizontalAltitude(time, lat, lon, moon) {
    const {lambda,beta,distance,ob}=orbitalPosition(time,moon);
    const x=cos(lambda)*cos(beta), y=sin(lambda)*cos(beta)*cos(ob)-sin(beta)*sin(ob);
    const z=sin(lambda)*cos(beta)*sin(ob)+sin(beta)*cos(ob);
    const ra=atan2(y,x), dec=asin(z);
    const jd=time/86400000+2440587.5;
    const hour=wrap(280.46061837+360.98564736629*(jd-2451545)+lon-ra);
    const alt=asin(sin(lat)*sin(dec)+cos(lat)*cos(dec)*cos(hour));
    // Geocentric Moon altitude threshold includes parallax, refraction and semidiameter.
    return alt-(moon ? .7275*asin(1/distance)-.5667 : SUN_HORIZON);
}
export function riseSet(start,end,lat,lon,moon=false) {
    if (![start,end,lat,lon].every(Number.isFinite)||end<=start||end-start>26*3600000||Math.abs(lat)>90||Math.abs(lon)>180) return {rise:null,set:null};
    const result={rise:null,set:null};
    let a=start, av=horizontalAltitude(a,lat,lon,moon);
    while(a<end){
        const b=Math.min(end,a+HORIZON_STEP), bv=horizontalAltitude(b,lat,lon,moon);
        if ((av<0&&bv>=0)||(av>=0&&bv<0)) {
            const key=av<0?'rise':'set';
            let lo=a,hi=b;
            for(let i=0;i<18;i++){
                const mid=(lo+hi)/2;
                if ((horizontalAltitude(mid,lat,lon,moon)>=0)===(av>=0)) lo=mid;else hi=mid;
            }
            const t=(lo+hi)/2;
            if(t<end-1000&&result[key]===null)result[key]=t;
        }
        a=b;av=bv;
    }
    return result;
}
// The phase uses the same approximate ecliptic positions as rise/set, not a
// fixed 29.5-day calendar. Disk orientation is the conventional schematic.
export function lunarPhase(time) {
    const sun=orbitalPosition(time,false), moon=orbitalPosition(time,true);
    const angle=wrap(moon.lambda-sun.lambda);
    const fraction=(1-cos(angle)*cos(moon.beta))/2;
    const names=['New moon','Waxing crescent','First quarter','Waxing gibbous','Full moon','Waning gibbous','Last quarter','Waning crescent'];
    return {fraction, waxing:angle<180, name:names[Math.round(angle/45)%8]};
}
// Bounds are the selected city's midnight-to-midnight interval in UTC milliseconds.
export function dayEvents(coords, [start,end]) {
    if (!Array.isArray(coords)) return null;
    const [lat,lon]=coords;
    if (![lat,lon].every(Number.isFinite)||Math.abs(lat)>90||Math.abs(lon)>180) return null;
    const location = [lat, lon];
    const span = end - start;
    let solar = null;
    if (Number.isFinite(span) && span > 0 && span <= 26 * 3600000) {
        const steps = Math.ceil(span / HORIZON_STEP);
        // Use elapsed time across the whole civil day, including clock changes.
        // Elevation is measured relative to the common rise/set threshold.
        const samples = Array.from({length: steps + 1}, (_, i) =>
            horizontalAltitude(start + span * i / steps, lat, lon, false));
        solar = {start, end, coords: location, samples};
    }
    return {
        coords:location,
        sun:riseSet(start,end,lat,lon),
        moon:riseSet(start,end,lat,lon,true),
        solar,
    };
}

export function solarPosition(solar, now) {
    if (!solar || !(now >= solar.start && now < solar.end)) return null;
    const elevation = horizontalAltitude(now, ...solar.coords, false);
    return {progress: (now - solar.start) / (solar.end - solar.start), elevation, isDay: elevation >= 0};
}

// Rise/set can bracket one daylight interval, or split it at local midnight.
// With no crossings, the model's starting elevation distinguishes full day from night.
export function daylightDuration([start, end], rise, set, solar) {
    if (Number.isFinite(rise) && Number.isFinite(set)) {
        if (set === rise) return null;
        return set > rise ? set - rise : set - start + end - rise;
    }
    if (!solar) return null;
    if (Number.isFinite(rise)) return end - rise;
    if (Number.isFinite(set)) return set - start;
    return solar.samples[0] >= 0 ? end - start : 0;
}
