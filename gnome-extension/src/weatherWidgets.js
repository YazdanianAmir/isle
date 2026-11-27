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
const RAD=Math.PI/180;
// Phase 7d: quiet, cached metric symbols; retain the original text and units.
const metricPaths = {
    Feels: '<path d="M9 3a3 3 0 0 1 6 0v10a5 5 0 1 1-6 0Z"/><path d="M12 8v9"/><circle cx="12" cy="18" r="1.7" fill="#d4e6f6" stroke="none"/>',
    Wind: '<path d="M3 8h13a2.5 2.5 0 1 0-2.5-2.5M3 12h17a2 2 0 1 1-2 2M3 16h10a2.5 2.5 0 1 1-2.5 2.5"/>',
    Humidity: '<path d="M12 2C9 7 5 11 5 15a7 7 0 0 0 14 0c0-4-4-8-7-13Z"/><path d="M8 15a4 4 0 0 0 4 4"/>',
    Rain: '<path d="M3 12a9 9 0 0 1 18 0H3Zm9 0v7a2.5 2.5 0 0 0 5 0M12 3V2"/>',
};
const metricIcons = new Map();

function weatherDetail(text, showIcon, iconSize=15) {
    const detail = label(text, 'isle-cal-weather-detail');
    if (!showIcon)
        return detail;
    const kind = text.split(' ', 1)[0];
    if (!Object.hasOwn(metricPaths, kind))
        return detail;
    try {
        if (!metricIcons.has(kind)) {
            const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#d4e6f6" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">${metricPaths[kind]}</svg>`;
            metricIcons.set(kind, Gio.BytesIcon.new(new GLib.Bytes(new TextEncoder().encode(svg))));
        }
        const row = new St.BoxLayout({y_align: Clutter.ActorAlign.CENTER, style: 'spacing: 6px;'});
        row.add_child(new St.Icon({gicon: metricIcons.get(kind), icon_size: iconSize,
            opacity: 200, y_align: Clutter.ActorAlign.CENTER}));
        row.add_child(detail);
        return row;
    } catch (_) {
        // Metric text is always available, even if loading vector art fails.
        return detail;
    }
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
function setForecastSelected(button, selected, compact) {
    button.checked = selected;
    const inset = compact ? 'padding: 0;' :
        `padding: 4px 5px; border: 1px solid ${selected ? 'rgba(151,199,255,0.36)' : 'transparent'};`;
    button.set_style(`border-radius: 8px; ${inset}${selected ? ' background-color: rgba(110,170,255,0.17);' : ''}`);
}


const tint=(cr,r,g,b,a=1)=>cr.setSourceRGBA(r,g,b,a);
// All illustrations are small native Cairo drawing areas, repainting only
// as Clutter requests. No timeline, continuous animation or extra request.
function graphic(kind,value) {
    const area=new St.DrawingArea({style:kind==='range'?'height: 8px; min-width: 36px;':kind==='pressure'?'height: 13px;':kind==='wind'?'width: 18px; height: 18px;':'width: 60px; height: 38px;',
        x_expand:kind==='pressure'||kind==='range',y_align:Clutter.ActorAlign.CENTER,accessible_name:kind==='range'?'Temperature range relative to all forecast days':kind==='pressure'?'Pressure scale, 960 to 1060 hPa':kind==='wind'?'Wind direction, from compass bearing':'Schematic illuminated lunar disk'});
    area.connect('repaint',a=>{
        const cr=a.get_context(),[w,h]=a.get_surface_size();
        try {
            if(w<=0||h<=0)return;
            if(kind==='range') {
                const left=3,right=Math.max(left,w-3),y=h/2;
                cr.setLineCap(1);cr.setLineWidth(Math.min(4,h));
                tint(cr,.72,.80,.92,.18);cr.moveTo(left,y);cr.lineTo(right,y);cr.stroke();
                if(value){
                    const x1=left+(right-left)*value.start,x2=left+(right-left)*value.end;
                    // A few interpolated segments avoid extra drawing dependencies.
                    if(x2-x1<1){tint(cr,.72,.85,.98);cr.arc(x1,y,2,0,2*Math.PI);cr.fill();}
                    else for(let i=0;i<12;i++){const t=i/11;tint(cr,.48+.52*t,.73+.08*t,1-.50*t);cr.moveTo(x1+(x2-x1)*i/12,y);cr.lineTo(x1+(x2-x1)*(i+1)/12,y);cr.stroke();}
                }
            }else if(kind==='pressure') {
                cr.scale(w/100,h/20);
                for(let i=0;i<29;i++){
                    tint(cr,.69,.80,.92,.38);cr.setLineWidth(.8);cr.moveTo(3+i*94/28,9);cr.lineTo(3+i*94/28,18);cr.stroke();
                }
                if(value!==null){const x=3+94*Math.max(0,Math.min(1,(value-960)/100));tint(cr,.9,.95,1);cr.moveTo(x-2,2);cr.lineTo(x+2,2);cr.lineTo(x,7);cr.closePath();cr.fill();}
            }else if(kind==='wind'){
                cr.translate(w/2,h/2);const r=Math.min(w,h)*.42;
                tint(cr,.68,.79,.94,.5);cr.setLineWidth(1);cr.arc(0,0,r,0,2*Math.PI);cr.stroke();
                cr.moveTo(0,-r);cr.lineTo(0,-r+3);cr.stroke();
                if(value!==null){cr.rotate(value*RAD);tint(cr,1,.76,.38);cr.moveTo(0,-r+2);cr.lineTo(-r*.35,r*.45);cr.lineTo(0,r*.2);cr.lineTo(r*.35,r*.45);cr.closePath();cr.fill();}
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
                : (aboveHorizon ? [1, .78, .42] : [.57, .74, 1]);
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
                    ink.addColorStopRGBA(start, ...color, 1);
                    ink.addColorStopRGBA(end, ...color, 1);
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
function detailRow(name,value,prominent=false,bar=null,compact=false) {
    const row=new St.BoxLayout({style:'spacing: 5px;'});
    const title=detailLabel(name,true);title.x_expand=!compact;row.add_child(title);
    const val=bar?bar(44,prominent?12:9):detailLabel(value??'—',false,prominent);val.x_align=Clutter.ActorAlign.END;row.add_child(val);
    if (compact && !bar) {
        title.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        val.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    }
    return row;
}
// Placeholder shapes; one page-owned pulse animates only eligible visible bars.
function skeletonBar(width,height,expand=false){
    return new St.Widget({x_expand:expand,x_align:expand?Clutter.ActorAlign.FILL:Clutter.ActorAlign.START,y_align:Clutter.ActorAlign.CENTER,
        style:`${width?`width: ${width}px;`:''} height: ${height}px; border-radius: 5px; background-color: rgba(255,255,255,0.12);`});
}
function detailTile(title, compact=false) {
    const tile=new St.BoxLayout({...VERTICAL,x_expand:true,y_expand:true,y_align:Clutter.ActorAlign.FILL,style:`${compact?'spacing: 1px; padding: 5px 8px;':'spacing: 3px; padding: 6px 10px;'} border-radius: 12px; background-color: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.08);`});
    if(title)tile.add_child(label(title,'isle-cal-day-name'));return tile;
}

function metricScale(kind,value){
    const area=new St.DrawingArea({style:'height: 9px; min-width: 30px;',x_expand:true});
    area.connect('repaint',a=>{const cr=a.get_context();try{const [w,h]=a.get_surface_size();if(w<=4||h<=4)return;
        const max=kind==='UV'?12:kind==='EU AQI'?120:100;
        const palette=kind==='UV'?[[.34,.75,.42],[.92,.82,.31],[.94,.54,.27],[.84,.29,.34],[.62,.4,.78]]:kind==='EU AQI'?[[.28,.8,.73],[.55,.76,.36],[.92,.79,.36],[.92,.5,.28],[.81,.28,.35],[.63,.38,.75]]:[[.45,.73,.97]];
        const edges=kind==='UV'?[0,3,6,8,11,12]:kind==='EU AQI'?[0,20,40,60,80,100,120]:[0,100];cr.setLineWidth(3);
        palette.forEach((c,i)=>{tint(cr,...c,Number.isFinite(value)?.85:.25);cr.moveTo(3+(w-6)*edges[i]/max,h/2);cr.lineTo(3+(w-6)*edges[i+1]/max,h/2);cr.stroke();});
        if(Number.isFinite(value)){tint(cr,1,1,1,.95);cr.arc(3+(w-6)*Math.min(1,Math.max(0,value/max)),h/2,2.7,0,2*Math.PI);cr.fill();}
    }finally{cr.$dispose();}});return area;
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

function forecastRow(item,title,selected,colorful,geometry,onPick,bar=null,compactIconSize=0){
    const day=item?.day;
    const expand = !bar && !compactIconSize;
    const cell = new St.BoxLayout({...VERTICAL,x_expand:true,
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
        cell.set_style('spacing: 1px;');
        const top=new St.BoxLayout({style:'spacing: 6px;',y_align:Clutter.ActorAlign.CENTER});
        if(bar){
            top.add_child(bar(70,12));top.add_child(new St.Widget({x_expand:true}));top.add_child(bar(18,18));
        }else{
            top.add_child(label(title,'isle-cal-world-city',{x_expand:true,y_align:Clutter.ActorAlign.CENTER}));
            top.add_child(dailyIcon(item.icon,colorful));
        }
        cell.add_child(top);
        const range=new St.BoxLayout({style:'spacing: 6px;',y_align:Clutter.ActorAlign.CENTER});
        range.add_child(bar?bar(22,9):label(`${day.low}°`,'isle-cal-weather-temp',{opacity:170}));
        range.add_child(bar?bar(0,5,true):graphic('range',geometry));
        range.add_child(bar?bar(22,9):label(`${day.high}°`,'isle-cal-weather-temp'));
        cell.add_child(range);
    }
    const button=new St.Button({style_class:'isle-tab',child:cell,x_expand:true,y_expand:expand,can_focus:!bar,reactive:!bar,
        accessible_name:bar?'Forecast loading':`${title}, ${day.summary}, high ${day.high}, low ${day.low}`});
    setForecastSelected(button,!bar&&selected,compactIconSize);
    if(!bar)button.connect('clicked',onPick);
    return button;
}
function weatherDetails({pressure,pressureText,dew,visText,windName,bearing}={},bar=null){
        const details=detailTile('Weather details',true);
        details.add_child(detailRow('Pressure',pressureText,true,bar));
        details.add_child(bar?bar(0,9,true):graphic('pressure',pressure));
        details.add_child(detailRow('Dew point',dew,false,bar));
        details.add_child(detailRow('Visibility',visText,false,bar));
        const windRow=detailRow('Wind from',windName,false,bar);
        if (!bar) {
            const compass = graphic('wind',bearing?.degrees ?? null);
            compass.opacity = bearing ? 255 : 0;
            windRow.add_child(compass);
        }
        details.add_child(windRow);
        if (!bar) {
            for (const row of details.get_children().slice(1)) {
                row.y_expand = true;
                row.y_align = Clutter.ActorAlign.CENTER;
            }
        }
        details.x_align=Clutter.ActorAlign.FILL;return details;
}
const illuminationText = phase => `${(phase.fraction * 100).toFixed(1)}% illuminated`;

function astronomyTiles({sunTitle='Sun', sunRows=[], moonRows=[], solar, lunar, phase, daylightText}={}, bar=null) {
    const sunTile = detailTile(null, true);
    const heading = new St.BoxLayout({style: 'spacing: 4px;'});
    const title = label(sunTitle, 'isle-cal-day-name', {x_expand: true});
    title.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    heading.add_child(title);
    const daylight = bar ? bar(95, 14) : detailLabel(daylightText, false, true);
    if (!bar) daylight.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    heading.add_child(daylight);
    sunTile.add_child(heading);

    const layout = new DetailRowLayout();
    layout.gap = 4;
    layout.firstShare = .40;
    const sunBody = new St.Widget({layout_manager: layout, y_expand: true, y_align: Clutter.ActorAlign.FILL});
    const sunReadings = new St.BoxLayout({...VERTICAL, style: 'spacing: 1px;', y_align: Clutter.ActorAlign.CENTER});
    const sunTimes = new St.BoxLayout({...VERTICAL, style: 'spacing: 2px; min-height: 28px;'});
    sunTimes.add_child(detailRow('Rise', sunRows[0], false, bar, true));
    sunTimes.add_child(detailRow('Set', sunRows[1], false, bar, true));
    sunReadings.add_child(sunTimes);
    // Reserve a line so the plot has the same height with a future date selected.
    const status = bar ? bar(28, 14) : detailLabel(' ', true, true);
    sunReadings.add_child(status);
    // The readings set the minimum height, and the plot fills the allocated body.
    const plot = bar ? bar(TRAJECTORY_PLOT_WIDTH, 0, true) : trajectoryPlot(solar);
    if (bar) plot.y_align = Clutter.ActorAlign.FILL;
    sunBody.add_child(sunReadings);
    sunBody.add_child(plot);
    sunTile.add_child(sunBody);
    if (!bar) {
        sunTile.setSolarPosition = position => {
            if (plot.trajectoryPosition?.progress === position?.progress) return;
            const text = position ? (position.isDay ? 'Day' : 'Night') : ' ';
            if (status.text !== text) status.text = text;
            plot.trajectoryPosition = position;
            plot.queue_repaint();
        };
    }

    const moonTile = detailTile(null, true);
    const moonHeading = new St.BoxLayout({style: 'spacing: 4px;'});
    moonHeading.add_child(label('Moon · approx.', 'isle-cal-day-name', {x_expand: true}));
    const moonStatus = bar ? bar(74, 9) : detailLabel(' ', true);
    if (!bar) moonStatus.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    moonStatus.y_align = Clutter.ActorAlign.CENTER;
    moonHeading.add_child(moonStatus);
    moonTile.add_child(moonHeading);

    const moonLayout = new DetailRowLayout();
    moonLayout.gap = 4;
    moonLayout.firstShare = .50;
    const moonBody = new St.Widget({layout_manager: moonLayout, y_expand: true, y_align: Clutter.ActorAlign.FILL});
    const moonReadings = new St.BoxLayout({...VERTICAL, style: 'spacing: 1px;', y_align: Clutter.ActorAlign.CENTER});
    const diskAndTimes = new St.BoxLayout({style: 'spacing: 4px;'});
    const illustration = bar ? bar(28, 28) : graphic('moon', phase);
    if (!bar) illustration.set_style('width: 28px; height: 28px;');
    diskAndTimes.add_child(illustration);
    const moonTimes = new St.BoxLayout({...VERTICAL, style: 'spacing: 2px; min-height: 28px;'});
    moonTimes.add_child(detailRow('Rise', moonRows[0], false, bar, true));
    moonTimes.add_child(detailRow('Set', moonRows[1], false, bar, true));
    diskAndTimes.add_child(moonTimes);
    moonReadings.add_child(diskAndTimes);

    const illumination = bar ? bar(95, 14) : detailLabel(illuminationText(phase), false, true);
    const phaseName = bar ? bar(80, 9) : detailLabel(phase.name, true);
    if (!bar) {
        illumination.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        phaseName.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
    }
    moonReadings.add_child(illumination);
    moonReadings.add_child(phaseName);

    const moonPlot = bar ? bar(TRAJECTORY_PLOT_WIDTH, 0, true) : trajectoryPlot(lunar, true);
    if (bar) moonPlot.y_align = Clutter.ActorAlign.FILL;
    moonBody.add_child(moonReadings);
    moonBody.add_child(moonPlot);
    moonTile.add_child(moonBody);
    if (!bar) {
        moonTile.setLunarPhase = phase => {
            const text = illuminationText(phase);
            if (illumination.text !== text) illumination.text = text;
            if (phaseName.text !== phase.name) phaseName.text = phase.name;
            illustration.setLunarPhase(phase);
        };
        moonTile.setLunarPosition = position => {
            if (moonPlot.trajectoryPosition?.progress === position?.progress) return;
            const text = position ? (position.aboveHorizon ? 'Above horizon' : 'Below horizon') : ' ';
            if (moonStatus.text !== text) moonStatus.text = text;
            moonPlot.trajectoryPosition = position;
            moonPlot.queue_repaint();
        };
    }
    return [sunTile, moonTile];
}
function renderPollen(tile, {pollen=[], covered, pollenDay, airStatus, loading, stale}={}, placeholder=null) {
    const peaks = pollen.filter(p => p.value > 0).slice(0,3);
    const heading = label('Pollen'+(peaks.length?' · grains/m³':'')+(stale&&pollen.length?' · cached':''),'isle-cal-day-name');
    heading.clutter_text.ellipsize=Pango.EllipsizeMode.END;
    tile.add_child(heading);
    tile.accessible_name = null;
    if (placeholder) {
        tile.add_child(placeholder(100,14));
        tile.add_child(placeholder(76,9));
        return null;
    }

    // Two measured text lines in every state. Share a line between readings
    // so the Sun and Moon never have to move to make room for more species.
    if (!pollen.length) {
        const status = !covered ? 'Outside CAMS coverage' :
            pollenDay && airStatus ? airStatus : 'No forecast for this date';
        tile.add_child(detailLabel(status,true));
        const context = new St.BoxLayout({style:'spacing: 5px;'});
        context.add_child(detailLabel('Daily peaks · grains/m³',true));
        const bar = loading && covered && pollenDay ? skeletonBar(32,9) : null;
        if (bar) context.add_child(bar);
        tile.add_child(context);
        return bar;
    }

    const coverage = `${pollen.length} of 6 types available`;
    if (!peaks.length) {
        tile.add_child(detailLabel('0 grains/m³ forecast'));
        tile.add_child(detailLabel(coverage,true));
        return null;
    }

    const reading = p => {
        const name = p.name[0].toUpperCase()+p.name.slice(1);
        const value = p.value < 1 ? Number(p.value.toFixed(2)) : Math.round(p.value);
        return `${name} ${value}`;
    };
    const summary = detailLabel(peaks.slice(0,2).map(reading).join(' · '));
    tile.add_child(summary);
    const tail = peaks.length === 3 ? `${reading(peaks[2])} · ${pollen.length}/6 types` : coverage;
    tile.add_child(detailLabel(tail,true));
    tile.accessible_name = [heading.text,...peaks.map(reading),coverage].join(', ');
    return null;
}
function renderDailyPeaks(tile,{gust=null,rain=null,amount=null,uv=null,aqi=null,uvText,aqiText,stale,loading}={},placeholder=null){
    let bar=null;
            tile.add_child(label('Daily peaks'+(stale?' · cached':''),'isle-cal-day-name'));
            tile.add_child(detailRow('Gusts',gust===null?'—':`${Math.round(gust)} km/h`,false,placeholder));
            tile.add_child(detailRow('Rain chance',rain===null?'—':`${Math.round(rain)}%`,false,placeholder));
            tile.add_child(detailRow('Hourly rain max',amount===null?'—':`${Number(amount.toFixed(1))} mm`,false,placeholder));
            for(const [name,value,sub] of [['UV',uv,uvText],['EU AQI',aqi,aqiText]]){
                const row=new St.BoxLayout({style:'spacing: 5px;',y_align:Clutter.ActorAlign.CENTER});
                row.add_child(detailLabel(name,true));row.add_child(placeholder?placeholder(0,5,true):metricScale(name,value));
                if(placeholder)row.add_child(placeholder(44,10));
                else if(name==='EU AQI'&&value===null&&loading){
                    const slot = new St.Widget({layout_manager: new Clutter.BinLayout()});
                    const reference = detailLabel('—',false,true);
                    reference.opacity = 0;
                    bar = skeletonBar(44,10);
                    slot.add_child(reference);
                    slot.add_child(bar);
                    row.add_child(slot);
                }
                else row.add_child(detailLabel(value===null?'—':`${name==='UV'?value.toFixed(1):Math.round(value)} · ${sub}`,false,true));
                tile.add_child(row);
            }

    return bar;
}
function weatherCard(graph,graphEnabled) {
        const view={};
        view.weatherView = new St.BoxLayout({...VERTICAL, style_class: 'isle-cal-weather-view', x_expand: true,
            y_expand: true, visible: false});
        view.cityBar = new St.BoxLayout({style_class: 'isle-cal-city-weather-bar', visible: false});
        view.cityName = label('', 'isle-cal-city-weather-name', {x_expand: true});
        view.cityName.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        view.cityBar.add_child(view.cityName);
        view.cityCredit = label('', 'isle-cal-city-weather-credit');
        view.cityCredit.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        view.cityBar.add_child(view.cityCredit);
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
    const bar=(...args)=>{const a=skeletonBar(...args);bars.push(a);return a;};
        const body=new St.BoxLayout({x_expand:true,y_align:Clutter.ActorAlign.START,style:'spacing: 8px;'});
        const main=new St.BoxLayout({...VERTICAL,x_expand:true,y_align:Clutter.ActorAlign.START,style:'spacing: 5px;'});
        body.add_child(main);
        const card=detailTile('Weather',true);card.y_expand=false;card.y_align=Clutter.ActorAlign.START;
        const status=label('', 'isle-cal-city-weather-status',{x_expand:true});
        status.clutter_text.ellipsize=Pango.EllipsizeMode.END;
        card.add_child(status);
        const top=new St.BoxLayout({style:'spacing: 12px; padding: 5px 0;'});
        top.add_child(bar(56,56));
        const temp=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 8px;'});
        temp.add_child(bar(84,26));temp.add_child(bar(120,12));top.add_child(temp);
        const stats=new St.BoxLayout({...VERTICAL,style:'spacing: 8px;'});
        for(let i=0;i<3;i++)stats.add_child(bar(90,10));top.add_child(stats);card.add_child(top);
        const metrics=new St.BoxLayout({style:'spacing: 6px;'});
        for(const name of ['Temperature','Wind','Humidity','Rain chance'])metrics.add_child(label(name,'isle-segment',{x_expand:true,opacity:145}));
        card.add_child(metrics);
        const plot=bar(0,plotHeight,true);card.add_child(plot);
        const marks=new St.BoxLayout({style:'spacing: 10px; padding: 6px 0;'});
        for(let i=0;i<5;i++){const marker=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 6px;',x_align:Clutter.ActorAlign.CENTER});for(const [w,h] of [[24,12],[32,9]]){const mark=bar(w,h);mark.x_align=Clutter.ActorAlign.CENTER;marker.add_child(mark);}marks.add_child(marker);}
        card.add_child(marks);main.add_child(card);
        const pair=detailPair();main.add_child(pair);
        const left=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 5px;'}),right=new St.BoxLayout({...VERTICAL,x_expand:true,style:'spacing: 5px;'});
        pair.add_child(left);pair.add_child(right);
        left.add_child(weatherDetails({},bar));
        const peaks=detailTile(null,true);renderDailyPeaks(peaks,{},bar);left.add_child(peaks);
        const pollen=detailTile(null,true);renderPollen(pollen,{},bar);right.add_child(pollen);
        for(const tile of astronomyTiles({},bar))right.add_child(tile);
        const sidebar=new St.BoxLayout({...VERTICAL,y_align:Clutter.ActorAlign.START,x_expand:false,style:forecastPanelStyle});
        sidebar.add_child(label('Forecast','isle-cal-day-name'));
        for(let i=0;i<7;i++)sidebar.add_child(forecastRow(null,null,false,false,null,null,bar));
        body.add_child(sidebar);
        const view=new St.ScrollView({style_class:'isle-weather-dashboard-scroll',hscrollbar_policy:St.PolicyType.NEVER,vscrollbar_policy:St.PolicyType.AUTOMATIC,x_expand:true,y_expand:true,visible:false,reactive:false});
        view.set_child(body);
    return {view,status,plot,sidebar,bars};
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

export { tint, weatherDetail, forecastPanelStyle, graphic, detailLabel, detailRow, skeletonBar, detailTile, metricScale, detailPair, cardWidths, DetailRowLayout, loadingDashboard, forecastRow, setForecastSelected, weatherDetails, astronomyTiles, renderPollen, renderDailyPeaks, weatherCard, LoadingPulse };
