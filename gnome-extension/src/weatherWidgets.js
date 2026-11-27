// SPDX-License-Identifier: GPL-3.0-or-later
// Reusable Weather presentation components. No forecast state or networking.
import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';
import {VERTICAL, px} from './compat.js';
import {label} from './widgets.js';
import * as Local from './localSettings.js';
import * as Weather from './weather.js';
import {SUN_HORIZON} from './weatherAstronomy.js';
// Phase 7d: quiet, cached metric symbols; retain the original text and units.
const metricPaths = {
    Feels: '<path d="M9 3a3 3 0 0 1 6 0v10a5 5 0 1 1-6 0Z"/><path d="M12 8v9"/><circle cx="12" cy="18" r="1.7" fill="#d4e6f6" stroke="none"/>',
    Wind: '<path d="M3 8h13a2.5 2.5 0 1 0-2.5-2.5M3 12h17a2 2 0 1 1-2 2M3 16h10a2.5 2.5 0 1 1-2.5 2.5"/>',
    Humidity: '<path d="M12 2C9 7 5 11 5 15a7 7 0 0 0 14 0c0-4-4-8-7-13Z"/><path d="M8 15a4 4 0 0 0 4 4"/>',
    Pollen: '<path d="M12 22V5M12 9C8 9 6 6 6 3c4 0 6 3 6 6Zm0 5c4 0 6-3 6-6-4 0-6 3-6 6Zm0 5c-4 0-6-3-6-6 4 0 6 3 6 6Z"/>',
    Rain: '<path d="M3 12a9 9 0 0 1 18 0H3Zm9 0v7a2.5 2.5 0 0 0 5 0M12 3V2"/>',
    Sliders: '<path d="M3 6h5m4 0h9M3 12h10m4 0h4M3 18h3m4 0h11"/><circle cx="10" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="8" cy="18" r="2"/>',
    Bars: '<rect x="3.5" y="11" width="3" height="9" rx="1"/><rect x="10.5" y="4" width="3" height="16" rx="1"/><rect x="17.5" y="8" width="3" height="12" rx="1"/>',
    Calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-13 4h1m3 0h1m3 0h1m-9 3h1m3 0h1m3 0h1"/>',
    Visibility: '<path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="2.8"/>',
    Pressure: '<path d="M4 19a9 9 0 1 1 16 0H4Zm8-3 4-4M6 14h1m5-6v1m5 5h1"/><circle cx="12" cy="16" r="1"/>',
    Dew: '<path d="M8 4c-2 3-5 6.4-5 9a5 5 0 0 0 8 4M16 5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0V5Zm2 5v7"/>',
    UV: '<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11 1.5 1.5M19 5l-1.5 1.5m-11 11L5 19"/>',
    AirQuality: '<path d="M21 3c.5 8-2.5 15-10 15a6 6 0 0 1-6-6C5 6 12 5 21 3ZM3 21 15 11"/>',
};
const metricIcons = new Map();

function metricIcon(kind, iconSize) {
    try {
        if (!metricIcons.has(kind)) {
            const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#d4e6f6" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">${metricPaths[kind]}</svg>`;
            metricIcons.set(kind, Gio.BytesIcon.new(new GLib.Bytes(new TextEncoder().encode(svg))));
        }
        return new St.Icon({gicon:metricIcons.get(kind), icon_size:iconSize, opacity:200, y_align:Clutter.ActorAlign.CENTER});
    } catch (_) {
        return new St.Widget({style:`width: ${iconSize}px;`});
    }
}

function weatherDetail(text, showIcon, iconSize=15) {
    const detail = label(text, 'isle-cal-weather-detail');
    const kind = text.split(' ', 1)[0];
    if (!showIcon || !Object.hasOwn(metricPaths,kind))
        return detail;
    const row = new St.BoxLayout({y_align:Clutter.ActorAlign.CENTER, style:'spacing: 6px;'});
    row.add_child(metricIcon(kind,iconSize));
    row.add_child(detail);
    return row;
}

// BoxLayout advances the next row by a whole pixel count. Round the
// measured height up first so fractional font metrics cannot lose space.
const ConditionReadingRow = GObject.registerClass(class ConditionReadingRow extends St.BoxLayout {
    vfunc_get_preferred_height(width) {
        return super.vfunc_get_preferred_height(width).map(Math.ceil);
    }
});

function conditionReading(name,labelText,value,bar=null) {
    const row = new ConditionReadingRow({style:'spacing: 8px;'});
    row.add_child(bar ? bar(14,14) : metricIcon(name,14));
    const title = bar ? bar(74,11) : detailLabel(labelText,true);
    title.x_expand = true;
    row.add_child(title);
    const reading = bar ? bar(42,11) : detailLabel(value??'—');
    reading.x_align = Clutter.ActorAlign.END;
    row.add_child(reading);
    return row;
}

// Static daily artwork, shared with the main illustration. No additional Sky
// instances, particles, animations, or image downloads for the forecast tiles.
const dailyArt = new Map();
function dailyIcon(name, colorful, size=22) {
    const props = {icon_size: size, x_align: Clutter.ActorAlign.CENTER};
    if (colorful && typeof Local.weatherArtwork === 'function') {
        try {
            if (!dailyArt.has(name)) {
                const svg = Local.weatherArtwork(name, false);
                dailyArt.set(name, svg ? Gio.BytesIcon.new(new GLib.Bytes(new TextEncoder().encode(svg))) : null);
            }
            const art = dailyArt.get(name);
            if (art) return new St.Icon({...props, gicon: art, fallback_icon_name: name});
        } catch (_) { /* retain the native symbolic icon */ }
    }
    return new St.Icon({...props, icon_name: name});
}
// One shared surface around the week. Individual rows use native tab hover
// and focus styling; only the selected day gets its own tinted highlight.
const forecastPanelStyle = 'spacing: 5px; padding: 7px; border-radius: 12px; background-color: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.08);';
function setForecastSelected(button, selected, compact, previousSelected=false) {
    button.checked = selected;
    const highlight = 'background-color: rgba(110,170,255,0.17);';
    if (compact || selected) {
        const inset = compact ? 'padding: 0;' : 'padding: 2px 5px; border: 1px solid rgba(151,199,255,0.25);';
        button.set_style(`border-radius: 8px; ${inset}${selected ? ` ${highlight}` : ''}`);
    } else {
        // Match the selected outline's content inset.
        button.set_style('border-radius: 8px; padding: 3px 6px;');
    }
    if (button.forecastDivider)
        button.forecastDivider.opacity = selected || previousSelected ? 0 : 255;
}


const tint=(cr,r,g,b,a=1)=>cr.setSourceRGBA(r,g,b,a);
// All illustrations are small native Cairo drawing areas, repainting only
// as Clutter requests. No timeline, continuous animation or extra request.
function graphic(kind,value) {
    const area=new St.DrawingArea({style:kind==='range'?'height: 8px; min-width: 36px;':'width: 26px; height: 26px;',
        x_expand:kind==='range',y_align:Clutter.ActorAlign.CENTER,
        accessible_name:kind==='range'?'Temperature range relative to all forecast days':'Schematic illuminated lunar disk'});
    area.connect('repaint',a=>{
        const cr=a.get_context(),[w,h]=a.get_surface_size();
        try {
            if(w<=0||h<=0)return;
            if(kind==='range') {
                const thickness = Math.min(px(5.5),h);
                const left = thickness / 2, right = Math.max(left,w-left), y = h / 2;
                cr.setLineCap(1);
                cr.setLineWidth(thickness);
                tint(cr,.72,.80,.92,.18);
                cr.moveTo(left,y);cr.lineTo(right,y);cr.stroke();
                if (value) {
                    const x1 = left+(right-left)*value.start, x2 = left+(right-left)*value.end;
                    if (x2-x1 < 1) {
                        tint(cr,.72,.85,.98);
                        cr.arc(x1,y,thickness/2,0,2*Math.PI);cr.fill();
                    } else {
                        const ink = new Cairo.LinearGradient(x1,0,x2,0);
                        ink.addColorStopRGBA(0,.48,.73,1,1);
                        ink.addColorStopRGBA(1,1,.81,.50,1);
                        cr.setSource(ink);
                        cr.moveTo(x1,y);cr.lineTo(x2,y);cr.stroke();
                    }
                }
            }else if(kind==='moon'&&value){
                cr.translate(w/2,h/2);const r=Math.min(w,h)*.40;
                tint(cr,.29,.34,.43);cr.arc(0,0,r,0,2*Math.PI);cr.fill();
                const sign=value.waxing?1:-1;
                tint(cr,.86,.90,.98);
                for(let i=0;i<=48;i++){const a=Math.PI*i/48;const x=sign*r*Math.sin(a),y=-r*Math.cos(a);if(i===0)cr.moveTo(x,y);else cr.lineTo(x,y);}
                for(let i=48;i>=0;i--){const a=Math.PI*i/48;cr.lineTo(sign*(1-2*value.fraction)*r*Math.sin(a),-r*Math.cos(a));}
                cr.closePath();cr.fill();tint(cr,.77,.84,.96,.5);cr.setLineWidth(.8);cr.arc(0,0,r,0,2*Math.PI);cr.stroke();
            }
        }finally{cr.$dispose();}
    });
    if (kind === 'moon') {
        area.setLunarPhase = phase => {
            if (value.fraction === phase.fraction && value.waxing === phase.waxing) return;
            value = phase;
            area.queue_repaint();
        };
    }
    return area;
}

const TRAJECTORY_PLOT_WIDTH = 44;
const TRAJECTORY_GLOW_RADIUS = 5.8;
const TRAJECTORY_ELEVATION_REFERENCE = 16;
const mapElevation = degrees => Math.asinh(degrees / TRAJECTORY_ELEVATION_REFERENCE);
const TRAJECTORY_ELEVATION_RANGE = mapElevation(91);
// Anchors are geometric elevations. Twilight anchors sit inside their bands
// so the stroke and marker blend continuously through the band boundaries.
const SOLAR_COLOR_STOPS = [
    [-18, [.57, .74, 1]],
    [-15, [.61, .54, .86]],
    [-9, [.77, .54, .75]],
    [(-6 + SUN_HORIZON) / 2, [1, .62, .37]],
    [SUN_HORIZON, [1, .78, .42]],
];

function solarColor(elevation) {
    const geometric = elevation + SUN_HORIZON;
    const high = SOLAR_COLOR_STOPS.findIndex(([degrees]) => geometric <= degrees);
    if (high <= 0)
        return SOLAR_COLOR_STOPS[high < 0 ? SOLAR_COLOR_STOPS.length-1 : 0][1];
    const [a,c1] = SOLAR_COLOR_STOPS[high-1], [b,c2] = SOLAR_COLOR_STOPS[high];
    const blend = (geometric-a)/(b-a);
    return c1.map((channel,i) => channel+(c2[i]-channel)*blend);
}

function solarStatus(position) {
    if (position.isDay) return 'Day';
    if (position.elevation + SUN_HORIZON <= -18) return 'Night';
    return position.rising ? 'Dawn' : 'Dusk';
}

function solarGradientStops(ink,samples,start,position) {
    const end = position.progress;
    const points = [[start,start === 0 ? samples[0] : 0]];
    for (let i = Math.floor(start*(samples.length-1))+1; i < samples.length; i++) {
        const progress = i/(samples.length-1);
        if (progress >= end) break;
        points.push([progress,samples[i]]);
    }
    points.push([end,position.elevation]);
    ink.addColorStopRGBA(start,...solarColor(points[0][1]),1);

    const descending = [...SOLAR_COLOR_STOPS].reverse();
    for (let i = 1; i < points.length; i++) {
        const [left,from] = points[i-1], [right,to] = points[i];
        const stops = from <= to ? SOLAR_COLOR_STOPS : descending;
        for (const [degrees,color] of stops) {
            const relative = degrees-SUN_HORIZON;
            if (relative > Math.min(from,to) && relative < Math.max(from,to)) {
                const fraction = (mapElevation(relative)-mapElevation(from))/(mapElevation(to)-mapElevation(from));
                ink.addColorStopRGBA(left+fraction*(right-left),...color,1);
            }
        }
        if (i === points.length-1 || (to + SUN_HORIZON >= -18 && to <= 0))
            ink.addColorStopRGBA(right,...solarColor(to),1);
    }
}

function trajectoryIntervalStart(samples, position, aboveHorizon) {
    const steps = samples.length - 1;
    let nextProgress = position.progress;
    let nextElevation = mapElevation(position.elevation);
    // Walk back to the last crossing on the plotted curve. An interval with no
    // earlier crossing on the selected date starts at the left edge.
    for (let i = Math.floor(position.progress * steps); i >= 0; i--) {
        const progress = i / steps;
        const elevation = mapElevation(samples[i]);
        if ((elevation >= 0) !== aboveHorizon)
            return progress - elevation * (nextProgress - progress) / (nextElevation - elevation);
        nextProgress = progress;
        nextElevation = elevation;
    }
    return 0;
}

function trajectoryPlot(trajectory, lunar = false) {
    const body = lunar ? 'Lunar' : 'Solar';
    const lunarElevationBounds = lunar && trajectory
        ? [Math.min(...trajectory.samples), Math.max(...trajectory.samples)] : null;
    const area = new St.DrawingArea({style: `min-width: ${TRAJECTORY_PLOT_WIDTH}px;`,
        x_expand: true, y_align: Clutter.ActorAlign.FILL,
        accessible_name: trajectory ? `${body} elevation across the selected city-local day` : `${body} trajectory unavailable`});
    area.trajectoryPosition = null;
    area.connect('repaint', actor => {
        const cr = actor.get_context(), [width, height] = actor.get_surface_size();
        try {
            const horizontalInset = px(6);
            const verticalInset = px(TRAJECTORY_GLOW_RADIUS);
            if (width <= 2 * horizontalInset || height <= 2 * verticalInset) return;
            const midpoint = height / 2;
            const x = progress => horizontalInset + progress * (width - 2 * horizontalInset);
            // Use the full body height with the same elevation mapping for every date.
            const elevationScale = (midpoint - verticalInset) / TRAJECTORY_ELEVATION_RANGE;
            const elevationOffset = elevation => mapElevation(elevation) * elevationScale;
            const position = actor.trajectoryPosition;
            let horizon = midpoint;
            if (lunarElevationBounds) {
                const [minimum, maximum] = lunarElevationBounds;
                const top = -elevationOffset(maximum);
                const bottom = -elevationOffset(minimum);
                const centeredHorizon = midpoint - (top + bottom) / 2;
                const marker = position ? -elevationOffset(position.elevation) : null;
                // Keep the guide visible and allow for a live marker beyond the sampled extrema.
                const guideInset = px(1);
                const lower = Math.max(guideInset, verticalInset - Math.min(top, marker ?? top));
                const upper = Math.min(height - guideInset, height - verticalInset - Math.max(bottom, marker ?? bottom));
                horizon = Math.max(lower, Math.min(upper, centeredHorizon));
            }
            const y = elevation => horizon - elevationOffset(elevation);
            cr.setLineCap(1);
            if (!trajectory) {
                tint(cr, .78, .83, .91, .55);
                cr.setLineWidth(px(1));
                cr.moveTo(width / 2 - px(3), horizon);
                cr.lineTo(width / 2 + px(3), horizon);
                cr.stroke();
                return;
            }

            const guide = new Cairo.LinearGradient(x(0), 0, x(1), 0);
            for (const [stop, alpha] of [[0, 0], [.28, .43], [.72, .43], [1, 0]])
                guide.addColorStopRGBA(stop, .78, .83, .91, alpha);
            cr.setSource(guide);
            cr.setLineWidth(px(.9));
            cr.moveTo(x(0), horizon);
            cr.lineTo(x(1), horizon);
            cr.stroke();

            const aboveHorizon = lunar ? position?.aboveHorizon : position?.isDay;
            const color = lunar
                ? (aboveHorizon ? [.80, .88, 1] : [.52, .67, .90])
                : (position ? solarColor(position.elevation) : null);
            const muted = lunar ? [.63, .71, .86, .52] : [.72, .77, .86, .52];
            cr.setLineJoin(1);
            const {samples} = trajectory;
            cr.moveTo(x(0), y(samples[0]));
            for (let i = 1; i < samples.length; i++)
                cr.lineTo(x(i / (samples.length - 1)), y(samples[i]));
            // A soft outline keeps the warm and cool strokes readable on tinted cards.
            tint(cr, .08, .11, .17, .52);
            cr.setLineWidth(px(3.2));
            cr.strokePreserve();
            tint(cr, ...muted);
            if (position) {
                const start = trajectoryIntervalStart(samples, position, aboveHorizon);
                const end = position.progress;
                if (start < end) {
                    const ink = new Cairo.LinearGradient(x(0), 0, x(1), 0);
                    ink.addColorStopRGBA(0, ...muted);
                    ink.addColorStopRGBA(start, ...muted);
                    if (lunar) {
                        ink.addColorStopRGBA(start, ...color, 1);
                        ink.addColorStopRGBA(end, ...color, 1);
                    } else {
                        solarGradientStops(ink,samples,start,position);
                    }
                    ink.addColorStopRGBA(end, ...muted);
                    ink.addColorStopRGBA(1, ...muted);
                    cr.setSource(ink);
                }
            }
            cr.setLineWidth(px(1.7));
            cr.stroke();

            if (position) {
                const markerX = x(position.progress), markerY = y(position.elevation);
                for (const [radius, alpha] of [[TRAJECTORY_GLOW_RADIUS, .24], [4.4, .38], [3.1, 1]]) {
                    tint(cr, ...color, alpha);
                    cr.arc(markerX, markerY, px(radius), 0, 2 * Math.PI);
                    cr.fill();
                }
                tint(cr, 1, 1, 1, .95);
                cr.arc(markerX, markerY, px(1.25), 0, 2 * Math.PI);
                cr.fill();
            }
        } finally {
            cr.$dispose();
        }
    });
    return area;
}

function detailLabel(text, muted=false, prominent=false) {
    const actor=label(text,'isle-cal-weather-detail',{opacity:muted?220:255});
    actor.set_style(`font-size: ${prominent?'1.04em':'0.88em'}; color: rgba(255,255,255,${muted?'0.78':'0.96'});${prominent?' font-weight: 600;':''}`);
    actor.clutter_text.ellipsize=Pango.EllipsizeMode.END;
    return actor;
}
// Placeholder shapes; one page-owned pulse animates only eligible visible bars.
function skeletonBar(width,height,expand=false){
    return new St.Widget({x_expand:expand,x_align:expand?Clutter.ActorAlign.FILL:Clutter.ActorAlign.START,y_align:Clutter.ActorAlign.CENTER,
        style:`${width?`width: ${width}px;`:''} ${height ? `height: ${height}px;` : ''} border-radius: 5px; background-color: rgba(255,255,255,0.12);`});
}
function detailTile(title, compact=false) {
    const tile=new St.BoxLayout({...VERTICAL,x_expand:true,y_expand:true,y_align:Clutter.ActorAlign.FILL,style:`${compact?'spacing: 1px; padding: 5px 8px;':'spacing: 3px; padding: 6px 10px;'} border-radius: 12px; background-color: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.08);`});
    if(title)tile.add_child(label(title,'isle-cal-day-name'));return tile;
}

// Preserve the category boundaries and palettes from the original scales.
const severityScales = {
    UV: {
        boundaries: [3, 6, 8, 11],
        labels: ['Low', 'Moderate', 'High', 'Very high', 'Extreme'],
        colors: [[.34,.75,.42], [.92,.82,.31], [.94,.54,.27], [.84,.29,.34], [.62,.4,.78]],
    },
    'EU AQI': {
        boundaries: [20, 40, 60, 80, 100],
        labels: ['Good', 'Fair', 'Moderate', 'Poor', 'Very poor', 'Extremely poor'],
        colors: [[.28,.8,.73], [.55,.76,.36], [.92,.79,.36], [.92,.5,.28], [.81,.28,.35], [.63,.38,.75]],
    },
};

function severityPill(kind, value) {
    const {boundaries, labels, colors} = severityScales[kind];
    const index = boundaries.findIndex(limit => kind === 'UV' ? value < limit : value <= limit);
    const category = index < 0 ? labels.length - 1 : index;
    return tintedSeverity(labels[category],colors[category]);
}

function tintedSeverity(text,color) {
    const pill = detailLabel(text);
    pill.set_style(severityStyle(color)+' font-size: 0.78em; padding: 1px 5px; border-radius: 8px;');
    pill.y_align = Clutter.ActorAlign.CENTER;
    return pill;
}

function severityStyle(color) {
    const [r,g,b] = color.map(channel => Math.round(channel * 255));
    return `background-color: rgba(${r},${g},${b},0.23); color: rgb(${Math.round((r+255)/2)},${Math.round((g+255)/2)},${Math.round((b+255)/2)});`;
}

// Divide the available width proportionally, subject to measured minimums.
function cardWidths(width, minimums, gap=px(5), firstShare=.60) {
    gap=Math.max(0,Math.min(Math.floor(width),Math.round(gap)));
    const room=Math.max(0,Math.floor(width)-gap);
    if(minimums.length!==2)return [room+gap];
    const [a,b]=minimums.map(v=>Math.max(0,Math.ceil(v)));
    let first=Math.round(room*firstShare);
    if(a+b<=room)first=Math.max(a,Math.min(room-b,first));
    else if(a+b>0)first=Math.round(room*a/(a+b));
    return [first,room-first];
}
const DetailRowLayout=GObject.registerClass(class DetailRowLayout extends Clutter.LayoutManager {
    gap = 5;
    firstShare = .60;

    vfunc_get_preferred_width(container,height){
        const children=container.get_children();if(!children.length)return [0,0];
        const widths=children.map(c=>c.get_preferred_width(height));const gap=Math.round(px(this.gap))*(children.length-1);
        return [0,1].map(i=>Math.ceil(widths.reduce((sum,w)=>sum+w[i],gap)));
    }
    vfunc_get_preferred_height(container,width){
        const children=container.get_children();if(!children.length)return [0,0];
        const sizes=cardWidths(width<0?this.vfunc_get_preferred_width(container,-1)[1]:width,children.map(c=>c.get_preferred_width(-1)[0]),px(this.gap),this.firstShare);
        const heights=children.map((c,i)=>c.get_preferred_height(sizes[i]));
        return [0,1].map(i=>Math.ceil(Math.max(...heights.map(h=>h[i]))));
    }
    vfunc_allocate(container,box){
        const children=container.get_children();if(!children.length)return;
        const left=Math.ceil(box.x1),top=Math.ceil(box.y1),right=Math.max(left,Math.floor(box.x1+box.get_width())),bottom=Math.max(top,Math.floor(box.y1+box.get_height()));
        const gap=Math.min(Math.round(px(this.gap)),right-left);
        const sizes=cardWidths(right-left,children.map(c=>c.get_preferred_width(-1)[0]),gap,this.firstShare);
        let x=left;
        children.forEach((c,i)=>{const end=Math.min(right,x+sizes[i]);c.allocate(Clutter.ActorBox.new(x,top,end,bottom));x=Math.min(right,end+gap);});
    }
});
function detailPair(){return new St.Widget({layout_manager:new DetailRowLayout(),x_expand:true});}

function forecastRow(item,title,selected,colorful,geometry,onPick,bar=null,compactIconSize=0,separator=false,previousSelected=false){
    const day=item?.day;
    const iconSize = 42;
    const expand = !compactIconSize;
    const cell = new St.BoxLayout({...(compactIconSize ? VERTICAL : {}),x_expand:true,
        y_align:expand ? Clutter.ActorAlign.CENTER : Clutter.ActorAlign.FILL});
    if (compactIconSize) {
        cell.style_class = 'isle-weather-overview-day';
        const center = {x_align:Clutter.ActorAlign.CENTER};
        const date = label(title,'isle-cal-weather-detail',center);
        date.clutter_text.ellipsize=Pango.EllipsizeMode.END;
        cell.add_child(date);
        cell.add_child(dailyIcon(item.icon,colorful,compactIconSize));
        cell.add_child(label(`${day.high}° / ${day.low}°`,'isle-cal-weather-temp',center));
    } else {
        cell.set_style('spacing: 4px;');
        // The date track uses a font-relative width so every row leaves
        // the same remaining space for the illustration and temperature bar.
        const date = new St.BoxLayout({...VERTICAL, y_align:Clutter.ActorAlign.CENTER, style:'width: 3.8em;'});
        const weekday = bar ? bar(33,12) : label(title,'isle-cal-world-city isle-weather-forecast-weekday');
        if (!bar) weekday.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        date.add_child(weekday);
        date.add_child(bar ? bar(30,9) : detailLabel(item.calendarDate,true));
        cell.add_child(date);
        const illustration = bar ? bar(iconSize,iconSize) : dailyIcon(item.icon,colorful,iconSize);
        illustration.y_align = Clutter.ActorAlign.CENTER;
        cell.add_child(illustration);
        const range = new St.BoxLayout({...VERTICAL, x_expand:true, y_align:Clutter.ActorAlign.CENTER, style:'spacing: 2px;'});
        const temperatures = new St.BoxLayout({style:'spacing: 4px;'});
        const minimum=bar?bar(18,9):label(`${day.low}°`,'isle-cal-weather-temp',{opacity:195});
        minimum.x_expand=true;
        temperatures.add_child(minimum);
        temperatures.add_child(bar?bar(18,9):label(`${day.high}°`,'isle-cal-weather-temp'));
        range.add_child(temperatures);
        range.add_child(bar?bar(0,8,true):graphic('range',geometry));
        cell.add_child(range);
    }
    const button=new St.Button({style_class:'isle-tab',child:cell,x_expand:true,y_expand:expand,can_focus:!bar,reactive:!bar,
        accessible_name:bar?'Forecast loading':`${title}${item.calendarDate ? `, ${item.calendarDate}` : ''}, ${day.summary}, high ${day.high}, low ${day.low}`});
    if (!bar) button.connect('clicked',onPick);
    if (compactIconSize) {
        setForecastSelected(button,selected,compactIconSize);
        return button;
    }

    const entry = new St.BoxLayout({...VERTICAL,x_expand:true,y_expand:true});
    if (separator) {
        // Reuse the strip's former two-pixel spacing as a real layout gap.
        // Opacity leaves the gap allocated next to the selected row.
        const gap = new St.BoxLayout({...VERTICAL,style:'padding: 1px 6px 0;'});
        button.forecastDivider = new St.Widget({style:'height: 1px; background-color: rgba(255,255,255,0.10);'});
        gap.add_child(button.forecastDivider);
        entry.add_child(gap);
    }
    entry.add_child(button);
    entry.forecastButton = button;
    setForecastSelected(button,!bar&&selected,0,previousSelected);
    return entry;
}
const metricDividerColor = 'rgba(255,255,255,0.12)';
const metricDivider = `1px solid ${metricDividerColor}`;
// Move the card's three ordinary child gaps below the conditions row.
const dashboardCardStyle = 'padding: 6px 10px; spacing: 0;';

function verticalDelimiter(color, inset) {
    const delimiter = new St.Widget({layout_manager:new Clutter.BinLayout(),
        x_align:Clutter.ActorAlign.CENTER,y_expand:true,style:`padding: ${inset}px 0;`});
    delimiter.add_child(new St.Widget({y_expand:true,style:`width: 1px; background-color: ${color};`}));
    return delimiter;
}

function dashboardConditions() {
    const view = new St.Widget({layout_manager:new Clutter.BinLayout(),x_expand:true,
        style:'padding: 0 2px 6px;'});
    const columns = new St.BoxLayout({x_expand:true,y_expand:true,style:'spacing: 16px;'});
    columns.layout_manager.homogeneous = true;

    const left = new St.BoxLayout({...VERTICAL});
    const current = new St.BoxLayout({style:'spacing: 8px; padding: 0 6px;',x_expand:true,
        y_align:Clutter.ActorAlign.CENTER,y_expand:true});
    // The sky's animated layers expand. Keep that expansion inside its slot
    // so the adjacent temperature and summary can take the remaining width.
    const illustration = new St.Bin({x_expand:false,y_align:Clutter.ActorAlign.CENTER});
    current.add_child(illustration);
    left.add_child(current);

    // Fill the horizontal slot before centering the readings. Clutter's
    // horizontal BoxLayout can center a non-expanding slot on a half pixel.
    const right = new St.BoxLayout({...VERTICAL,x_expand:true});
    const readings = new St.BoxLayout({...VERTICAL,x_align:Clutter.ActorAlign.CENTER,
        y_align:Clutter.ActorAlign.CENTER,y_expand:true,style:'spacing: 1px; min-width: 12em;'});
    right.add_child(readings);

    columns.add_child(left);
    columns.add_child(right);
    view.add_child(columns);
    view.add_child(verticalDelimiter('rgba(255,255,255,0.16)',6));
    return {view,current,illustration,readings};
}

function metricHeading(text, icon) {
    const heading = new St.BoxLayout({style:'spacing: 4px;'});
    heading.add_child(metricIcon(icon,15));
    const title = label(text,'isle-cal-day-name',{x_expand:true,y_align:Clutter.ActorAlign.CENTER});
    title.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    heading.add_child(title);
    return {heading,title};
}

function forecastHeading() {
    return metricHeading('Forecast','Calendar').heading;
}

function metricCell({name,icon,text,severityKind = name,severity,tooltip,loading},placeholder,attachTooltip) {
    const cell = new St.BoxLayout({x_expand:true,style:'spacing: 6px; padding: 2px 7px;'});
    cell.add_child(placeholder ? placeholder(21,21) : metricIcon(icon,21));
    const readings = new St.BoxLayout({...VERTICAL, x_expand:true, y_align:Clutter.ActorAlign.CENTER});
    readings.add_child(detailLabel(name,true));
    const value = new St.BoxLayout({style:'spacing: 4px;'});
    const pill = Number.isFinite(severity) && !placeholder ? severityPill(severityKind,severity) : null;
    const pulse = loading && !placeholder ? skeletonBar(32,14) : null;
    value.add_child(placeholder ? placeholder(48,14) : pulse ?? detailLabel(text??'—',false,true));
    if (placeholder && (severityKind === 'UV' || severityKind === 'EU AQI'))
        value.add_child(placeholder(34,11));
    else if (pill)
        value.add_child(pill);
    readings.add_child(value);
    cell.add_child(readings);
    if (tooltip && !placeholder)
        attachTooltip?.(cell,tooltip,[name,text,pill?.text].filter(Boolean).join(' '));
    return {cell,pulse};
}

function metricGrid(tile, metrics, placeholder, attachTooltip) {
    let loadingBar = null;
    const grid = new St.BoxLayout({...VERTICAL, y_expand:true});
    grid.layout_manager.homogeneous = true;
    for (let i = 0; i < metrics.length; i += 2) {
        const row = new St.BoxLayout({x_expand:true,y_expand:true});
        row.layout_manager.homogeneous = true;
        for (const metric of metrics.slice(i,i+2)) {
            const {cell,pulse} = metricCell(metric,placeholder,attachTooltip);
            loadingBar = pulse ?? loadingBar;
            row.add_child(cell);
        }
        const rowSurface = new St.Widget({layout_manager:new Clutter.BinLayout(),y_expand:true});
        rowSurface.add_child(row);
        rowSurface.add_child(verticalDelimiter(metricDividerColor,5));
        grid.add_child(rowSurface);
    }
    // Overlay the rules so style borders cannot affect either column's
    // allocation or disappear between individually allocated cells.
    const surface = new St.Widget({layout_manager:new Clutter.BinLayout(),y_expand:true});
    grid.x_expand = true;
    surface.add_child(grid);
    surface.add_child(new St.Widget({y_align:Clutter.ActorAlign.CENTER,x_expand:true,
        style:`height: 1px; margin: 0 2px; background-color: ${metricDividerColor};`}));
    tile.add_child(surface);
    return loadingBar;
}

function weatherDetails({pressureText,dew,visText,uv,stale}={},bar=null,attachTooltip=null){
    const tile = detailTile(null,true);
    tile.add_child(metricHeading(stale ? 'Weather details · cached' : 'Weather details','Sliders').heading);
    metricGrid(tile, [
        {name:'Visibility', icon:'Visibility', text:visText},
        {name:'Pressure', icon:'Pressure', text:pressureText, tooltip:'Pressure scale · 960–1060 hPa'},
        {name:'Dew point', icon:'Dew', text:dew},
        {name:'UV index', icon:'UV', text:Number.isFinite(uv)?uv.toFixed(1):null,
            severityKind:'UV', severity:uv, tooltip:'UV index · Low <3 · Moderate 3–<6 · High 6–<8 · Very high 8–<11 · Extreme ≥11'},
    ], bar, attachTooltip);
    return tile;
}
const illuminationText = phase => `${(phase.fraction * 100).toFixed(1)}% illuminated`;
const ASTRONOMY_PLOT_HEIGHT = 72;
const ASTRONOMY_PLOT_MIN_HEIGHT = 54;

function dashboardGraphStyle(height) {
    return `height: ${height}px; min-height: 36px;`;
}

function astronomySection(title, events, trajectory, lunar, bar) {
    const tile = new St.BoxLayout({...VERTICAL, x_expand:true, y_expand:true,
        style: lunar ? `padding-top: 1px; border-top: ${metricDivider};` : null});
    const heading = new St.BoxLayout({style:'spacing: 4px;'});
    const headingTitle = label(title,'isle-cal-day-name',{x_expand:true});
    headingTitle.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    heading.add_child(headingTitle);
    tile.add_child(heading);

    const plot = bar ? bar(0,0,true) : trajectoryPlot(trajectory,lunar);
    const size = `height: ${ASTRONOMY_PLOT_HEIGHT}px; min-height: ${ASTRONOMY_PLOT_MIN_HEIGHT}px;`;
    plot.set_style(bar ? `${plot.get_style()} ${size}` : `min-width: ${TRAJECTORY_PLOT_WIDTH}px; ${size}`);
    plot.y_expand = true;
    plot.y_align = Clutter.ActorAlign.FILL;
    tile.add_child(plot);

    const times = new St.BoxLayout({style:'spacing: 3px;'});
    const rise = bar ? bar(57,12) : detailLabel(`Rise ${events[0]}`,true);
    rise.x_expand = true;
    times.add_child(rise);
    const set = bar ? bar(55,12) : detailLabel(`Set ${events[1]}`,true);
    set.x_align = Clutter.ActorAlign.END;
    times.add_child(set);
    tile.add_child(times);
    return {tile,heading,plot,times,set};
}

function sunSection({sunTitle='Sun',sunRows=[],solar,daylightText},bar) {
    const {tile,heading,plot,times,set} = astronomySection(sunTitle,sunRows,solar,false,bar);
    const daylight = bar ? bar(81,12) : detailLabel(daylightText,true);
    if (!bar) daylight.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    heading.add_child(daylight);
    const status = bar ? bar(30,12) : detailLabel(' ');
    status.x_align = Clutter.ActorAlign.CENTER;
    set.x_expand = true;
    times.insert_child_at_index(status,1);
    if (!bar) {
        tile.setSolarPosition = position => {
            if (plot.trajectoryPosition?.progress === position?.progress) return;
            const text = position ? solarStatus(position) : ' ';
            if (status.text !== text) status.text = text;
            if (position) {
                const rgb = solarColor(position.elevation).map(channel => Math.round(channel * 255));
                const style = `font-size: 0.88em; color: rgb(${rgb.join(',')});`;
                if (status.get_style() !== style) status.set_style(style);
            }
            plot.trajectoryPosition = position;
            plot.queue_repaint();
        };
    }
    return tile;
}

function moonSection({moonRows=[],lunar,phase},bar) {
    const {tile,heading,plot} = astronomySection('Moon · approx.',moonRows,lunar,true,bar);
    const status = bar ? bar(73,12) : detailLabel(' ',true);
    status.x_align = Clutter.ActorAlign.END;
    if (!bar) status.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    heading.add_child(status);
    const phaseRow = new St.BoxLayout({style:'spacing: 4px;'});
    const illustration = bar ? bar(26,26) : graphic('moon',phase);
    phaseRow.add_child(illustration);
    const readings = new St.BoxLayout({...VERTICAL, y_align:Clutter.ActorAlign.CENTER});
    const illumination = bar ? bar(91,13) : detailLabel(illuminationText(phase),false,true);
    const phaseName = bar ? bar(76,11) : detailLabel(phase.name,true);
    if (!bar) {
        illumination.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        phaseName.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    }
    readings.add_child(illumination);
    readings.add_child(phaseName);
    phaseRow.add_child(readings);
    tile.add_child(phaseRow);
    if (!bar) {
        tile.setLunarPhase = phase => {
            const text = illuminationText(phase);
            if (illumination.text !== text) illumination.text = text;
            if (phaseName.text !== phase.name) phaseName.text = phase.name;
            illustration.setLunarPhase(phase);
        };
        tile.setLunarPosition = position => {
            if (plot.trajectoryPosition?.progress === position?.progress) return;
            const text = position ? (position.aboveHorizon ? 'Above horizon' : 'Below horizon') : ' ';
            if (status.text !== text) status.text = text;
            plot.trajectoryPosition = position;
            plot.queue_repaint();
        };
    }
    return tile;
}

function astronomyTiles(data={},bar=null) {
    return [sunSection(data,bar),moonSection(data,bar)];
}
function pollenButton(onToggle) {
    const content = new St.BoxLayout({style:'spacing: 3px;'});
    content.add_child(metricIcon('Pollen',12));
    const name = detailLabel('Pollen');
    content.add_child(name);
    content.add_child(new St.Icon({icon_name:'pan-down-symbolic',icon_size:10,y_align:Clutter.ActorAlign.CENTER}));
    const button = new St.Button({style_class:'isle-tab',child:content,can_focus:true,y_align:Clutter.ActorAlign.CENTER});
    button.connect('clicked',onToggle);
    button.update = (level,status) => {
        name.text = level === null ? 'Pollen' : `Pollen · ${severityScales.UV.labels[level]}`;
        button.accessible_name = `${name.text}. ${status}`;
        button.set_style('padding: 1px 5px; border-radius: 7px;'+(level === null ? '' : severityStyle(severityScales.UV.colors[level])));
        name.opacity = level === null ? 175 : 255;
    };
    return button;
}

function renderPollen(tile,{readings,status,recent}) {
    const wrap = actor => {
        actor.clutter_text.line_wrap = true;
        actor.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        actor.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        return actor;
    };
    tile.add_child(wrap(label('Pollen forecast','isle-cal-day-name')));
    tile.add_child(wrap(detailLabel(status,true)));
    const columns = new Clutter.GridLayout({column_spacing:px(5)});
    const grid = new St.Widget({layout_manager:columns,x_expand:true});
    tile.add_child(grid);
    for (const [row,{name,value,level}] of readings.entries()) {
        const species = wrap(detailLabel(name[0].toUpperCase()+name.slice(1),true));
        species.x_expand = true;
        columns.attach(species,0,row,1,1);
        const rounded = value === null ? null : Number(value.toFixed(2));
        const text = value === null ? 'Unavailable' : `${value > 0 && rounded === 0 ? '<0.01' : rounded} grains/m³`;
        const concentration = wrap(detailLabel(text));
        concentration.x_align = Clutter.ActorAlign.END;
        concentration.clutter_text.line_alignment = Pango.Alignment.RIGHT;
        columns.attach(concentration,1,row,1,1);
        if (level !== null) {
            const severity = wrap(tintedSeverity(severityScales.UV.labels[level],severityScales.UV.colors[level]));
            severity.x_align = Clutter.ActorAlign.START;
            columns.attach(severity,2,row,1,1);
        }
    }
    tile.add_child(new St.Widget({style:`height: 1px; margin: 5px 0 4px; background-color: ${metricDividerColor};`}));
    tile.add_child(wrap(detailLabel(`Cached forecasts · ${recent.days} days before today`,true)));
    tile.add_child(wrap(detailLabel(recent.species.length ? recent.species.join(' · ') : 'No previous pollen activity cached',true)));
}

function dailyConditionsCard(pollen,bar=null) {
    const tile = detailTile(null,true);
    const {heading,title} = metricHeading('Daily conditions','Bars');
    if (bar || pollen) heading.add_child(bar ? bar(62,15) : pollen);
    tile.add_child(heading);
    const grid = new St.BoxLayout({...VERTICAL,x_expand:true,y_expand:true});
    tile.add_child(grid);
    return {tile,title,grid};
}

function renderDailyConditions({title,grid},{gust=null,rain=null,amount=null,aqi=null,stale,loading}={},bar=null,attachTooltip=null){
    title.text = stale ? 'Daily conditions · cached' : 'Daily conditions';
    grid.destroy_all_children();
    return metricGrid(grid, [
        {name:'Peak gusts', icon:'Wind', text:gust===null?null:`${Math.round(gust)} km/h`},
        {name:'Peak rain chance', icon:'Rain', text:rain===null?null:`${Math.round(rain)}%`},
        {name:'Precipitation', icon:'Humidity', text:amount===null?null:`${Number(amount.toFixed(1))} mm`},
        {name:'EU AQI', icon:'AirQuality', text:aqi===null?null:`${Math.round(aqi)}`, severity:aqi, loading:aqi===null&&loading,
            tooltip:'EU AQI · Good 0–20 · Fair >20–40 · Moderate >40–60 · Poor >60–80 · Very poor >80–100 · Extremely poor >100'},
    ], bar, attachTooltip);
}
function weatherCard(graph,graphEnabled) {
        const view={};
        view.weatherView = new St.BoxLayout({...VERTICAL, style_class: 'isle-cal-weather-view', x_expand: true,
            y_expand: true, visible: false});
        view.cityBar = new St.BoxLayout({style_class: 'isle-cal-city-weather-bar', visible: false});
        view.cityIdentity = new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 1px;'});
        view.cityCountry = detailLabel('',true);
        view.cityIdentity.add_child(view.cityCountry);
        view.cityBar.add_child(view.cityIdentity);
        view.cityInfo = new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 1px;'});
        view.cityUpdate = new St.BoxLayout({x_align:Clutter.ActorAlign.END,style:'spacing: 4px;'});
        view.cityUpdate.add_child(new St.Icon({icon_name:'view-refresh-symbolic',icon_size:12,opacity:170}));
        view.cityName = label('', 'isle-cal-city-weather-credit');
        view.cityName.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        view.cityUpdate.add_child(view.cityName);
        view.cityInfo.add_child(view.cityUpdate);
        view.cityCredit = label('', 'isle-cal-city-weather-credit');
        view.cityCredit.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        view.cityInfo.add_child(view.cityCredit);
        view.cityBar.add_child(view.cityInfo);
        view.weatherView.add_child(view.cityBar);
        view.cityStatus = label('', 'isle-cal-city-weather-status', {visible: false, x_align: Clutter.ActorAlign.CENTER});
        view.weatherView.add_child(view.cityStatus);
        const top = view.weatherTop = new St.BoxLayout({style_class: 'isle-cal-weather-top'});
        view.sky = new Weather.Sky();
        top.add_child(view.sky);
        const now = view.weatherNow = new St.BoxLayout({...VERTICAL, x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        view.weatherBig = label('', 'isle-cal-weather-big');
        view.weatherSummary = label('', 'isle-cal-weather-summary');
        view.weatherSummary.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        now.add_child(view.weatherBig);
        now.add_child(view.weatherSummary);
        top.add_child(now);
        view.weatherDetails = new St.BoxLayout({...VERTICAL, style_class: 'isle-cal-weather-details',
            y_align: Clutter.ActorAlign.CENTER});
        top.add_child(view.weatherDetails);
        view.weatherView.add_child(top);
        view.weatherHours = new St.BoxLayout({style_class: 'isle-cal-weather-hours', x_expand: true});
        view.weatherView.add_child(view.weatherHours);
        view.weatherGraph = graph;
        view.weatherGraph.visible = graphEnabled;
        view.weatherHours.visible = !view.weatherGraph.visible;
        view.weatherView.add_child(view.weatherGraph);
        return view;
    }


function loadingDashboard(plotHeight){
    const bars=[];
    const bar=(...args)=>{const actor=skeletonBar(...args);bars.push(actor);return actor;};
    const body=new St.BoxLayout({x_expand:true,y_expand:true,style:'spacing: 8px;'});
    const main=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 5px;'});
    body.add_child(main);
    const card=detailTile(null,true);
    card.set_style(`${card.get_style()} ${dashboardCardStyle}`);
    const {view:top,current,illustration,readings} = dashboardConditions();
    const sky = bar(64,64);
    illustration.set_child(sky);
    const temp = new St.BoxLayout({...VERTICAL,x_expand:true,y_align:Clutter.ActorAlign.CENTER,style:'spacing: 2px;'});
    temp.add_child(bar(69,43));temp.add_child(bar(103,14));current.add_child(temp);
    for (const name of ['Feels','Wind','Humidity','Rain']) readings.add_child(conditionReading(name,null,null,bar));
    card.add_child(top);
    const metrics=new St.BoxLayout({style_class:'isle-segmented',style:'spacing: 1px;'});
    for(const name of ['Temperature','Wind · km/h','Humidity','Rain chance'])
        metrics.add_child(label(name,'isle-segment',{x_expand:true,opacity:145,style:'padding: 3px 6px;'}));
    card.add_child(metrics);
    const plot=bar(0,0,true);
    plot.set_style(`${plot.get_style()} ${dashboardGraphStyle(plotHeight)}`);
    plot.y_expand=true;plot.y_align=Clutter.ActorAlign.FILL;
    card.add_child(plot);
    const marks=new St.BoxLayout({style:'spacing: 6px; padding: 3px 0;'});
    for(let i=0;i<6;i++){
        const marker=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 2px;',x_align:Clutter.ActorAlign.CENTER});
        for(const [w,h] of [[22,12],[30,9]]){
            const mark=bar(w,h);mark.x_align=Clutter.ActorAlign.CENTER;marker.add_child(mark);
        }
        marks.add_child(marker);
    }
    card.add_child(marks);main.add_child(card);
    const pair=detailPair();pair.y_expand=true;main.add_child(pair);
    const left=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 5px;'});
    pair.add_child(left);
    left.add_child(weatherDetails({},bar));
    const daily=dailyConditionsCard(null,bar);renderDailyConditions(daily,{},bar);left.add_child(daily.tile);
    const astronomy=detailTile(null,true);
    pair.add_child(astronomy);
    for(const tile of astronomyTiles({},bar)) astronomy.add_child(tile);
    const sidebar=new St.BoxLayout({...VERTICAL,y_expand:true,style:forecastPanelStyle});
    sidebar.add_child(forecastHeading());
    const days = new St.BoxLayout({...VERTICAL,x_expand:true,y_expand:true});
    for(let i=0;i<7;i++) days.add_child(forecastRow(null,null,false,false,null,null,bar,0,i>0));
    sidebar.add_child(days);
    body.add_child(sidebar);
    const view=new St.ScrollView({style_class:'isle-weather-dashboard-scroll',hscrollbar_policy:St.PolicyType.NEVER,vscrollbar_policy:St.PolicyType.AUTOMATIC,x_expand:true,y_expand:true,visible:false});
    const scrollContent=new St.BoxLayout({...VERTICAL,x_expand:true});
    scrollContent.add_child(body);
    view.set_child(scrollContent);
    return {view,card,plot,sidebar,bars,sky};
}

// One native timeline per page; update only placeholder opacity, never layout or HTTP.
// A slow, low-frequency pulse keeps the card labels and backgrounds steady.
class LoadingPulse {
    constructor(owner){this.owner=owner;this.bars=[];this.timeline=null;this.last=-Infinity;}
    sync(bars, enabled){
        const next=enabled?bars:[];
        if(this.bars.length===next.length&&this.bars.every((a,i)=>a===next[i]))return;
        this.stop();this.bars=[...next];
        if(!this.bars.length)return;
        this.last=-Infinity;
        const timeline=new Clutter.Timeline({actor:this.owner,duration:1600,repeat_count:-1});
        this.timeline=timeline;
        timeline.connect('new-frame',(_timeline,ms)=>{
            if(this.timeline!==timeline||!this.owner.mapped)return;
            if(ms>=this.last&&ms-this.last<80)return;
            this.last=ms;
            const opacity=Math.round(130+125*(1-Math.cos(2*Math.PI*ms/1600))/2);
            for(const bar of this.bars)bar.opacity=opacity;
        });
        timeline.start();
    }
    stop(reset=true){
        const timeline=this.timeline;this.timeline=null;timeline?.stop();
        if(reset)for(const bar of this.bars)bar.opacity=255;
        this.bars=[];
    }
}

export { tint, weatherDetail, conditionReading, dashboardCardStyle, dashboardConditions, dashboardGraphStyle, forecastHeading, forecastPanelStyle, graphic, detailLabel, skeletonBar, detailTile, detailPair, cardWidths, DetailRowLayout, loadingDashboard, forecastRow, setForecastSelected, weatherDetails, astronomyTiles, pollenButton, renderPollen, dailyConditionsCard, renderDailyConditions, weatherCard, LoadingPulse };
