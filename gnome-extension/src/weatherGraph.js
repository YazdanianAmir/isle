// SPDX-License-Identifier: GPL-3.0-or-later
// Local Isle Calendar enhancement: native Cairo forecast curve and St annotations.
import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

import {VERTICAL, px} from './compat.js';
import * as Format from './format.js';
import {label} from './widgets.js';

// Plot every valid, distinct timestamp, in chronological order. Keep annotations sparse.
export function orderedHours(hours) {
    const unique = new Map();
    for (const hour of hours) {
        const time = Number(hour.time);
        const value = hour.value ?? hour.temp;
        if (Number.isFinite(time) && Number.isFinite(value) && Number.isFinite(hour.temp))
            unique.set(time, {...hour, time, value});
    }
    return [...unique.values()].sort((a, b) => a.time - b.time);
}

export function fraction(hours, hour) {
    const span = hours.at(-1).time - hours[0].time;
    return span ? (hour.time - hours[0].time) / span : 0.5;
}

// Choose real samples near equally spaced times; preserve both ends and avoid labels
// crowded by irregular provider intervals. This only reduces annotations, never the curve.
export function annotations(hours, limit = 6) {
    if (hours.length <= 1)
        return hours.slice();
    const chosen = [hours[0]];
    const minGap = 0.72 / (limit - 1);
    for (let i = 1; i < limit - 1; i++) {
        const target = i / (limit - 1);
        const candidates = hours.filter(h => fraction(hours, h) - fraction(hours, chosen.at(-1)) >= minGap &&
            1 - fraction(hours, h) >= minGap);
        if (!candidates.length)
            break;
        const nearest = candidates.reduce((a, b) => Math.abs(fraction(hours, a) - target) <= Math.abs(fraction(hours, b) - target) ? a : b);
        if (Math.abs(fraction(hours, nearest) - target) <= minGap)
            chosen.push(nearest);
    }
    chosen.push(hours.at(-1));
    return chosen;
}

export function plotPoints(hours, width, height, margin, inset) {
    if (!hours.length || width <= 0 || height <= 0)
        return [];
    margin = Math.min(margin, width / 4);
    inset = Math.min(inset, height / 4);
    const low = Math.min(...hours.map(h => h.value));
    const high = Math.max(...hours.map(h => h.value));
    // A flat or near-flat forecast should not look like a dramatic temperature swing.
    const span = Math.max(2, high - low);
    const middle = (low + high) / 2;
    return hours.map(h => ({hour: h,
        x: margin + fraction(hours, h) * (width - 2 * margin),
        y: height / 2 - (h.value - middle) / span * (height - 2 * inset)}));
}

// Relative thermal palette: cool blue, soft pearl, warm amber. No assumptions
// about the user's temperature unit, and no dramatic color changes on flat days.
export function thermalColors(points) {
    if (!points.length) return [];
    const values = points.map(p => p.hour.value);
    const low = Math.min(...values), high = Math.max(...values);
    const span = Math.max(2, high - low), middle = (low + high) / 2;
    const cold = [0.48, 0.77, 1.0], neutral = [0.78, 0.91, 0.96], warm = [1.0, 0.80, 0.48];
    return values.map(value => {
        const t = Math.max(0, Math.min(1, 0.5 + (value - middle) / span));
        const a = t < 0.5 ? cold : neutral, b = t < 0.5 ? neutral : warm;
        const mix = t < 0.5 ? 2 * t : 2 * t - 1;
        return a.map((v, i) => v + (b[i] - v) * mix);
    });
}

// Calculate annotation bounds in the same coordinate system as the curve.
export function markerPlacements(hours, markers, width, margin, gap) {
    margin = Math.min(margin, width / 4);
    const positions = markers.map(({hour, natural}) => {
        const size = Math.min(width, natural);
        const center = margin + fraction(hours, hour) * (width - 2 * margin);
        return {left: Math.max(0, Math.min(width - size, center - size / 2)), size};
    });
    let end = -Infinity;
    const last = positions.at(-1);
    return positions.map((p, i) => {
        const fits = p.left >= end + gap && (i === positions.length - 1 || i === 0 || p.left + p.size + gap <= last.left);
        if (fits) end = p.left + p.size;
        return {...p, fits};
    });
}

// Like Isle's native device and media layouts, allocate children directly inside
// the layout manager. BinLayout plus allocation notifications can stack cells
// at a common origin, especially when forecasts are rebuilt at the same width.
// Phase 7d2: measure the full marker, including a small allocation safety margin.
function markerWidth(cell) {
    return Math.ceil(cell.get_preferred_width(-1)[1]) + Math.ceil(px(2));
}

function markerHeight(cell, width) {
    return Math.ceil(cell.get_preferred_height(width)[1]) + Math.ceil(px(2));
}

export const ForecastMarkerLayout = GObject.registerClass(
class ForecastMarkerLayout extends Clutter.LayoutManager {
    vfunc_get_preferred_width(container, _forHeight) {
        const widths = container.get_children().map(markerWidth);
        return [0, Math.max(0, ...widths)];
    }

    vfunc_get_preferred_height(container, _forWidth) {
        const heights = container.get_children().map(cell => markerHeight(cell, markerWidth(cell)));
        const height = Math.max(0, ...heights);
        return [height, height];
    }

    vfunc_allocate(container, box) {
        const leftEdge = Math.ceil(box.x1), topEdge = Math.ceil(box.y1);
        const width = Math.floor(box.x1 + box.get_width()) - leftEdge;
        const height = Math.floor(box.y1 + box.get_height()) - topEdge;
        const cells = container.get_children();
        if (width <= 0 || height <= 0)
            return;
        const empty = cells.find(cell => cell._weatherEmpty);
        if (empty) {
            for (const cell of cells) {
                if (cell !== empty)
                    cell.allocate(Clutter.ActorBox.new(leftEdge, topEdge, leftEdge, topEdge));
            }
            const size = Math.min(width, markerWidth(empty)), h = Math.min(height, markerHeight(empty, size));
            const x = leftEdge + Math.floor((width - size) / 2), y = topEdge + Math.floor((height - h) / 2);
            empty.allocate(Clutter.ActorBox.new(x, y, x + size, y + h));
            return;
        }
        const markers = cells.map(cell => ({hour: cell._forecastHour, natural: markerWidth(cell)}));
        if (!markers.length)
            return;
        // The first/last selected samples are also the endpoints of the full curve.
        const positions = markerPlacements(markers.map(m => m.hour), markers, width, px(38), px(3));
        cells.forEach((cell, i) => {
            const {left, size, fits} = positions[i];
            const h = Math.min(height, markerHeight(cell, size));
            const x = leftEdge + Math.round(left), y = topEdge + Math.floor((height - h) / 2);
            cell.allocate(Clutter.ActorBox.new(x, y, x + size, y + h));
            cell.opacity = fits ? 255 : 0;
        });
    }
});

const timeLabel = hour => hour.labelTime ?? Format.timeOfDay(GLib.DateTime.new_from_unix_local(Math.floor(hour.time / 1000)));

export function forecastMarker(hour, value, time, icon) {
    const cell = new St.BoxLayout({...VERTICAL, style_class: 'isle-weather-graph-marker',
        x_align: Clutter.ActorAlign.FILL, y_align: Clutter.ActorAlign.FILL});
    const center = {x_align: Clutter.ActorAlign.CENTER};
    cell.add_child(label(value, 'isle-weather-graph-temp', center));
    cell.add_child(icon
        ? new St.Icon({icon_name: icon, style_class: 'isle-weather-graph-icon', ...center})
        : new St.Widget({style_class: 'isle-weather-graph-icon-slot', ...center}));
    cell.add_child(label(time, 'isle-weather-graph-time', {...center,
        y_align: Clutter.ActorAlign.FILL, style: 'padding: 1px 1px 2px;'}));
    cell._forecastHour = hour;
    return cell;
}

export function emptyForecastMarkers(strip, message) {
    // Measure a normal marker for the empty state without painting it.
    const reference = forecastMarker(null, '0°', '00:00');
    reference.opacity = 0;
    strip.add_child(reference);
    const empty = label(message, 'isle-weather-graph-empty', {x_align: Clutter.ActorAlign.CENTER});
    empty._weatherEmpty = true;
    strip.add_child(empty);
}

export const WeatherGraph = GObject.registerClass(
class WeatherGraph extends St.BoxLayout {
    _init() {
        super._init({...VERTICAL, style_class: 'isle-weather-graph', x_expand: true});
        this._hours = [];
        this._markers = [];
        this._plot = new St.DrawingArea({style_class: 'isle-weather-graph-plot', x_expand: true});
        this._plot.connect('repaint', area => this._paint(area));
        this._strip = new St.Widget({style_class: 'isle-weather-graph-strip',
            layout_manager: new ForecastMarkerLayout(), x_expand: true});
        this.add_child(this._plot);
        this.add_child(this._strip);
        this.setHours([]);
    }

    setHours(hours) {
        this._hours = orderedHours(hours);
        this._markers = [];
        this._strip.destroy_all_children();
        if (!this._hours.length)
            emptyForecastMarkers(this._strip, 'No hourly forecast available');
        for (const hour of annotations(this._hours)) {
            const cell = forecastMarker(hour, `${hour.temp}°`, timeLabel(hour), hour.icon);
            this._strip.add_child(cell);
            this._markers.push({hour, cell});
        }
        const has = this._hours.length > 0;
        this._plot.visible = true;
        this._strip.visible = true;
        this.accessible_name = has ? this._hours.map(h => `${timeLabel(h)} ${h.temp}°`).join(', ') : 'No hourly forecast available';
        this._strip.queue_relayout();
        this._plot.queue_repaint();
    }

    _paint(area) {
        const cr = area.get_context();
        try {
            const [width, height] = area.get_surface_size();
            const points = plotPoints(this._hours, width, height, px(38), px(10));
            if (!points.length)
                return;
            const first = points[0], last = points.at(-1);
            const trace = () => {
                cr.moveTo(first.x, first.y);
                for (let i = 1; i < points.length; i++) {
                    const a = points[i - 1], b = points[i], mid = (a.x + b.x) / 2;
                    // Horizontal control tangents keep the curve between actual sample values.
                    cr.curveTo(mid, a.y, mid, b.y, b.x, b.y);
                }
            };
            const bottom = height - px(3);
            const colors = thermalColors(points);
            // Quiet horizontal guides; they indicate relative height, not labeled degrees.
            if (points.length > 1) {
                for (const y of [height * 0.28, height * 0.53, height * 0.78]) {
                    cr.setSourceRGBA(0.86, 0.93, 1, 0.065);
                    cr.setLineWidth(px(0.7));
                    cr.moveTo(first.x, y); cr.lineTo(last.x, y); cr.stroke();
                }
                trace(); cr.lineTo(last.x, bottom); cr.lineTo(first.x, bottom); cr.closePath();
                const fill = new Cairo.LinearGradient(0, 0, 0, height);
                fill.addColorStopRGBA(0, 0.65, 0.83, 1.0, 0.28);
                fill.addColorStopRGBA(0.65, 0.58, 0.77, 0.96, 0.10);
                fill.addColorStopRGBA(1, 0.58, 0.77, 0.96, 0.015);
                cr.setSource(fill); cr.fill();
                // Three native Cairo strokes create a restrained halo without a blur filter.
                // Each gradient stop is aligned with the actual forecast timestamp.
                cr.setLineJoin(1); cr.setLineCap(1);
                for (const [thickness, alpha] of [[7, 0.055], [4, 0.13], [2, 0.98]]) {
                    const ink = new Cairo.LinearGradient(first.x, 0, last.x, 0);
                    points.forEach((p, i) => ink.addColorStopRGBA(fraction(this._hours, p.hour), ...colors[i], alpha));
                    trace(); cr.setSource(ink); cr.setLineWidth(px(thickness)); cr.stroke();
                }
            }
            const marked = new Set(this._markers.map(m => m.hour.time));
            points.forEach((p, i) => {
                if (!marked.has(p.hour.time)) return;
                const color = colors[i];
                cr.setSourceRGBA(...color, 0.14);
                cr.setLineWidth(px(0.8)); cr.moveTo(p.x, p.y); cr.lineTo(p.x, bottom); cr.stroke();
                cr.setSourceRGBA(...color, 0.12);
                cr.arc(p.x, p.y, px(5.8), 0, 2 * Math.PI); cr.fill();
                cr.setSourceRGBA(...color, 0.25);
                cr.arc(p.x, p.y, px(4), 0, 2 * Math.PI); cr.fill();
                cr.setSourceRGBA(...color, 1);
                cr.arc(p.x, p.y, px(2.6), 0, 2 * Math.PI); cr.fill();
                cr.setSourceRGBA(1, 1, 1, 0.8);
                cr.arc(p.x, p.y, px(0.95), 0, 2 * Math.PI); cr.fill();
            });
        } finally {
            cr.$dispose();
        }
    }
});
