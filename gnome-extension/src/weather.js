// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 zickrian

// Shared GNOME location access and animated sky. Forecasts are owned by Advanced Weather.

import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {px} from './compat.js';

/** GNOME Shell's weather client, or null; shared, so nothing more is fetched or watched. */
export function shellClient() {
    return Main.panel.statusArea.dateMenu?._weatherItem?._weatherClient ?? null;
}

/** What moves in the sky for a GWeather icon name. */
export function skyOf(iconName) {
    for (const [part, sky] of [['storm', 'storm'], ['snow', 'snow'], ['showers', 'rain'], ['rain', 'rain'],
        ['fog', 'fog'], ['night', 'night'], ['clear', 'sun']]) {
        if (iconName.includes(part))
            return sky;
    }
    return 'cloud';
}

/** Where stars sit, as fractions of the sky. */
const STARS = [[0.14, 0.18], [0.82, 0.12], [0.76, 0.7]];
/** Particles per sky: how many, their style, how long one falls or twinkles (ms), and how far it falls (px). */
const PARTICLES = {
    rain: {count: 6, style: 'isle-sky-drop', ms: 650, fall: 24},
    storm: {count: 6, style: 'isle-sky-drop', ms: 520, fall: 24},
    snow: {count: 5, style: 'isle-sky-flake', ms: 2200, fall: 22},
    night: {count: STARS.length, style: 'isle-sky-star', ms: 1400, fall: 0},
};

/** The day's sky, its icon large: the sun turns, clouds drift, rain and snow fall, a storm flashes, stars twinkle.
 * Moves only between `play` and `stop`, and not at all with GNOME's animations off. */
export const Sky = GObject.registerClass(
class Sky extends St.Widget {
    _init() {
        super._init({style_class: 'isle-sky', layout_manager: new Clutter.BinLayout(), clip_to_allocation: true});
        this._icon = new St.Icon({style_class: 'isle-sky-icon', x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER});
        this._icon.set_pivot_point(0.5, 0.5);
        this._flash = new St.Widget({style_class: 'isle-sky-flash', x_expand: true, y_expand: true, opacity: 0});
        this._particles = new St.Widget({x_expand: true, y_expand: true});
        // Rain and snow come from under the cloud, stars sit behind the moon.
        this.add_child(this._flash);
        this.add_child(this._particles);
        this.add_child(this._icon);
        this._sky = '';
        this._playing = false;
    }

    set iconName(name) {
        if (this._icon.icon_name === name)
            return;
        this._icon.icon_name = name;
        this._sky = skyOf(name);
        if (this._playing)
            this.play();
    }

    get playing() {
        return this._playing;
    }

    play() {
        this.stop();
        this._playing = true;
        if (!St.Settings.get().enable_animations)
            return;
        const icon = this._icon;
        const loop = {repeatCount: -1, mode: Clutter.AnimationMode.EASE_IN_OUT_SINE};
        if (this._sky === 'sun') {
            icon.ease({rotation_angle_z: 360, duration: 14000, repeatCount: -1, mode: Clutter.AnimationMode.LINEAR});
        } else if (this._sky === 'cloud' || this._sky === 'fog') {
            icon.translation_x = -px(3);
            icon.ease({translation_x: px(3), duration: 3200, autoReverse: true, ...loop});
            if (this._sky === 'fog')
                icon.ease({opacity: 150, duration: 2400, autoReverse: true, ...loop});
        } else {
            // Floats a little while what is under it moves.
            icon.ease({translation_y: -px(1.5), duration: 1800, autoReverse: true, ...loop});
        }
        if (this._sky === 'storm')
            this._flashes();
        const particles = PARTICLES[this._sky];
        if (!particles)
            return;
        const refined = this._localArt === true;
        const fallbackSize = px(refined ? 80 : 52);
        const [width, height] = [this.width > 1 ? this.width : fallbackSize, this.height > 1 ? this.height : fallbackSize];
        for (let i = 0; i < particles.count; i++) {
            const dot = new St.Widget({style_class: particles.style});
            this._particles.add_child(dot);
            const delay = Math.round(particles.ms * i / particles.count);
            if (!particles.fall) {
                dot.set_position(STARS[i][0] * width, STARS[i][1] * height);
                dot.opacity = 60;
                dot.ease({opacity: 255, duration: particles.ms, delay, autoReverse: true, ...loop});
                continue;
            }
            if (refined) {
                // Distinct lanes, soft precipitation; keep the original actors and transitions.
                const snow = this._sky === 'snow';
                const lane = (i * (snow ? 2 : 5)) % particles.count;
                const x = width * (0.24 + 0.52 * lane / (particles.count - 1));
                const y = height * (0.53 + 0.025 * (i % 3));
                const fall = Math.min(px(snow ? 20 : 19), height * 0.25);
                const drift = snow ? px(i % 2 ? 3 : -3) : -fall * 0.27;
                const duration = Math.round(particles.ms * (0.88 + 0.055 * i));
                const stagger = Math.round(duration * i / particles.count);
                const size = snow ? 2 + (i % 3) * 0.5 : 1.25;
                dot.set_style(snow
                    ? `width: ${size}px; height: ${size}px; border-radius: ${size}px; background-color: rgba(225, 241, 255, 0.8);`
                    : `width: ${size}px; height: ${5 + i % 3}px; border-radius: 1px; background-gradient-direction: vertical; background-gradient-start: rgba(180, 220, 250, 0.08); background-gradient-end: rgba(194, 232, 255, 0.80); background-color: transparent;`);
                dot.set_position(x, y);
                dot.rotation_angle_z = snow ? 0 : 15;
                dot.opacity = 0;
                dot.ease({translation_x: drift, translation_y: fall, duration, delay: stagger,
                    repeatCount: -1, mode: Clutter.AnimationMode.LINEAR});
                const fade = new Clutter.KeyframeTransition({property_name: 'opacity', duration,
                    delay: stagger, repeat_count: -1});
                fade.set_from(0);
                fade.set_to(0);
                fade.set_key_frames([0.24, 0.68]);
                fade.set_values(snow ? [190, 150] : [215, 165]);
                dot.add_transition('fade', fade);
                continue;
            }
            // Spread across under the cloud, falling from its middle out at the bottom.
            dot.set_position(width * (0.2 + 0.6 * ((i * 3) % particles.count) / (particles.count - 1)), height * 0.55);
            dot.opacity = 0;
            dot.ease({translation_y: px(particles.fall), duration: particles.ms, delay, repeatCount: -1,
                mode: Clutter.AnimationMode.EASE_IN_QUAD});
            // In, then out before the bottom.
            const fade = new Clutter.KeyframeTransition({property_name: 'opacity', duration: particles.ms,
                delay, repeat_count: -1});
            fade.set_from(0);
            fade.set_to(0);
            fade.set_key_frames([0.2, 0.75]);
            fade.set_values([255, 200]);
            dot.add_transition('fade', fade);
        }
    }

    /** Two quick flashes now and then. */
    _flashes() {
        const flash = new Clutter.KeyframeTransition({property_name: 'opacity', duration: 5000, repeat_count: -1});
        flash.set_from(0);
        flash.set_to(0);
        flash.set_key_frames([0.84, 0.86, 0.89, 0.91, 0.95]);
        flash.set_values(this._localArt ? [0, 65, 0, 38, 0] : [0, 170, 0, 110, 0]);
        this._flash.add_transition('flash', flash);
    }

    stop() {
        this._playing = false;
        this._icon.remove_all_transitions();
        this._flash.remove_all_transitions();
        this._icon.set({rotation_angle_z: 0, translation_x: 0, translation_y: 0, opacity: 255});
        this._flash.opacity = 0;
        this._particles.destroy_all_children();
    }
});
