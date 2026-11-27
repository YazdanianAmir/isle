// SPDX-License-Identifier: GPL-3.0-or-later
// Local customization settings, scoped to Isle. No background polling.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

const palettes = {"cloud": [[105.0, 127.0, 155.0, 0.27], [48.0, 58.0, 75.0, 0.14]], "sun": [[166.0, 128.0, 66.0, 0.32], [85.0, 70.0, 45.0, 0.12]], "night": [[83.0, 92.0, 164.0, 0.34], [39.0, 43.0, 87.0, 0.16]], "fog": [[116.0, 154.0, 181.0, 0.34], [57.0, 82.0, 104.0, 0.13]], "rain": [[62.0, 119.0, 164.0, 0.36], [30.0, 53.0, 86.0, 0.16]], "snow": [[145.0, 180.0, 201.0, 0.33], [62.0, 87.0, 111.0, 0.16]], "storm": [[112.0, 91.0, 155.0, 0.36], [49.0, 43.0, 81.0, 0.16]]};
// Phase 7a: native paint only. Preserve the original palette as the source
// of each condition's hue; introduce a brighter upper light and deeper base.
export function weatherGradient(sky, intensity) {
    const [upper, lower] = palettes[sky] ?? palettes.cloud;
    const amount = Math.min(2, Math.max(0, intensity / 100));
    const clampAlpha = a => Math.min(1, Math.max(0, a)).toFixed(4);
    const rgba = (rgb, alpha) => `rgba(${rgb.map(v => Math.round(v)).join(', ')}, ${clampAlpha(alpha)})`;
    const light = upper.slice(0, 3).map(v => v + (255 - v) * 0.16);
    const base = lower.slice(0, 3).map(v => v * 0.78);
    const rim = upper.slice(0, 3).map(v => v + (255 - v) * 0.68);
    const border = amount === 0 ? rgba([255, 255, 255], 0.11) : rgba(rim, 0.11 + 0.11 * amount);
    const sheen = amount === 0 ? 'none' : `inset 0px 2px 12px 0px ${rgba(rim, 0.12 * amount)}`;
    return `background-gradient-direction: vertical; background-gradient-start: ${rgba(light, upper[3] * 1.45 * amount)}; background-gradient-end: ${rgba(base, lower[3] * 1.25 * amount)}; border-color: ${border}; box-shadow: ${sheen};`;
}

export function weatherSurfaceTint(sky, intensity) {
    const [[r, g, b, alpha]] = palettes[sky] ?? palettes.cloud;
    const amount = Math.min(2, Math.max(0, intensity / 100));
    return [r / 255, g / 255, b / 255, alpha * 0.65 * amount];
}

// Phase 7b2: cohesive weather artwork, with separate motion and still variants.
// The contributor's Sky actor owns and stops every existing animation.
const artCache = new Map();
const skyArtwork = new WeakMap();
const artDefs = `<defs>
  <radialGradient id="warm"><stop stop-color="#ffe1a0" stop-opacity=".4"/><stop offset="1" stop-color="#ffc078" stop-opacity="0"/></radialGradient>
  <radialGradient id="cool"><stop stop-color="#b3caff" stop-opacity=".30"/><stop offset="1" stop-color="#819ef7" stop-opacity="0"/></radialGradient>
  <radialGradient id="sun" cx=".35" cy=".28" r=".8"><stop stop-color="#fffbe2"/><stop offset=".55" stop-color="#ffda88"/><stop offset="1" stop-color="#e9a253"/></radialGradient>
  <linearGradient id="moon" x2=".65" y2="1"><stop stop-color="#fffbe9"/><stop offset=".55" stop-color="#dce6ff"/><stop offset="1" stop-color="#9aafe4"/></linearGradient>
  <linearGradient id="cloud" x1="0" y1="0" x2=".1" y2="1"><stop stop-color="#f2f7fc"/><stop offset=".48" stop-color="#c4d6e6"/><stop offset="1" stop-color="#879eb8"/></linearGradient>
  <linearGradient id="back" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#b9cbdf"/><stop offset="1" stop-color="#697f9c"/></linearGradient>
  <linearGradient id="storm" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#c4c9e2"/><stop offset="1" stop-color="#68728f"/></linearGradient>
  <linearGradient id="mist"><stop stop-color="#d6e8f6" stop-opacity="0"/><stop offset=".35" stop-color="#e0f0ff" stop-opacity=".7"/><stop offset=".7" stop-color="#a9c6df" stop-opacity=".45"/><stop offset="1" stop-color="#a9c6df" stop-opacity="0"/></linearGradient>
  <linearGradient id="rain" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#b6d8f8" stop-opacity="0"/><stop offset=".65" stop-color="#c4e6ff" stop-opacity=".8"/><stop offset="1" stop-color="#c4e6ff" stop-opacity=".32"/></linearGradient>
</defs>`;
const sunArt = `<circle cx="64" cy="64" r="63" fill="url(#warm)"/><g stroke="#ffdb97" stroke-width="3.4" stroke-linecap="round" opacity=".78"><path d="M64 12v13m0 78v13M12 64h13m78 0h13M27 27l9 9m56 56 9 9M27 101l9-9m56-56 9-9"/></g><circle cx="64" cy="64" r="33" fill="url(#sun)" stroke="#fff4cf" stroke-opacity=".65" stroke-width="1"/>`;
const moonArt = `<circle cx="64" cy="64" r="62" fill="url(#cool)"/><path d="M69 20a45 45 0 1 0 39 68A38 38 0 0 1 69 20Z" fill="url(#moon)" stroke="#e7eeff" stroke-opacity=".75" stroke-width="1"/>`;
const contour = 'M24 90C7 90 6 67 22 58c4-3 9-4 15-3C36 32 59 21 77 36c8 6 12 14 13 22 23-6 35 12 28 24-3 7-10 11-21 11H29Z';
const cloudArt = (dark=false) => `<path d="${contour}" transform="translate(21 -12) scale(.85)" fill="url(#back)" opacity=".78"/><path d="${contour}" fill="url(#${dark?'storm':'cloud'})" stroke="#e2ecfc" stroke-opacity=".34" stroke-width="1"/><path d="M40 53c1-12 13-21 25-17" fill="none" stroke="#fff" stroke-opacity=".27" stroke-width="2.4" stroke-linecap="round"/>`;
const snowflake = `<path d="M0-5v10M-4.3-2.5l8.6 5M-4.3 2.5l8.6-5" stroke="#e9f4ff" stroke-width="1.3" stroke-linecap="round" fill="none"/>`;
const rainStill = `<g fill="none" stroke="url(#rain)" stroke-width="2" stroke-linecap="round">${[[29,88,14],[48,99,15],[67,86,23],[86,101,12],[103,88,18]].map(([x,y,h])=>`<path d="M${x} ${y}l${-h*.28} ${h}"/>`).join('')}</g>`;
const snowStill = [[27,95,.8],[46,108,.6],[65,91,1],[82,113,.7],[102,99,.85]].map(([x,y,s])=>`<g transform="translate(${x} ${y}) scale(${s})" opacity=".85">${snowflake}</g>`).join('');
function artKind(name) {
    const key = name.replace(/-symbolic$/, '');
    const kinds = {'weather-clear':'sun', 'weather-clear-night':'night',
        'weather-few-clouds':'partly', 'weather-few-clouds-night':'partlyNight',
        'weather-overcast':'cloud', 'weather-fog':'fog', 'weather-showers':'rain',
        'weather-showers-scattered':'rain', 'weather-snow':'snow', 'weather-storm':'storm'};
    return Object.hasOwn(kinds, key) ? kinds[key] : null;
}
export function weatherArtwork(name, moving=false) {
    const kind = artKind(name);
    if (!kind) return null;
    const cloud = cloudArt(kind === 'storm');
    let body;
    switch (kind) {
    case 'sun': body = sunArt; break;
    case 'night': body = moonArt; break;
    case 'partly': case 'partlyNight':
        body = `<g transform="translate(18 0) scale(.75)">${kind === 'partly' ? sunArt : moonArt}</g><g transform="translate(0 25) scale(.86)">${cloud}</g>`; break;
    case 'cloud': body = `<circle cx="64" cy="60" r="62" fill="url(#cool)" opacity=".5"/>${cloud}`; break;
    case 'fog': body = `<circle cx="64" cy="54" r="60" fill="url(#cool)" opacity=".45"/><g transform="translate(13 -2) scale(.8)">${cloud}</g><g fill="none" stroke="url(#mist)" stroke-linecap="round"><path stroke-width="5" d="M12 82Q40 78 69 82T119 81"/><path stroke-width="4" d="M6 94Q34 90 68 94T113 93"/><path stroke-width="3" d="M20 105Q49 102 80 105T122 104"/></g>`; break;
    case 'rain': case 'snow':
        body = `${moving ? '' : kind === 'rain' ? rainStill : snowStill}<g transform="translate(4 -13) scale(.94)">${cloud}</g>`; break;
    case 'storm': body = `<circle cx="66" cy="64" r="63" fill="url(#cool)" opacity=".65"/>${moving?'':rainStill}<g transform="translate(4 -13) scale(.94)">${cloud}</g><path d="M68 72 52 97h13l-7 20 24-30H67l9-15Z" fill="url(#sun)" stroke="#fff0c8" stroke-opacity=".7" stroke-width="1" stroke-linejoin="round"/>`; break;
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">${artDefs}${body}</svg>`;
}
export function setWeatherIllustration(sky, name, enabled, animate=true) {
    const kind = enabled ? artKind(name) : null;
    const moving = Boolean(kind && animate && St.Settings.get().enable_animations);
    const key = JSON.stringify([name, enabled, moving]);
    if (skyArtwork.get(sky) === key) return;
    const wasPlaying = sky.playing;
    // Stop first: the contributor's setter would otherwise restart with the old mode.
    if (wasPlaying) sky.stop();
    sky._localArt = Boolean(kind);
    sky.iconName = name;
    const icon = sky._icon;
    icon.set_style(null);
    icon.fallback_icon_name = null;
    if (kind) {
        try {
            const cacheKey = `${kind}:${moving && ['rain','snow','storm'].includes(kind)}`;
            if (!artCache.has(cacheKey)) {
                const svg = weatherArtwork(name, moving);
                artCache.set(cacheKey, Gio.BytesIcon.new(new GLib.Bytes(new TextEncoder().encode(svg))));
            }
            icon.fallback_icon_name = name;
            icon.gicon = artCache.get(cacheKey);
            icon.set_style('icon-size: 64px;');
        } catch (error) {
            sky._localArt = false;
            icon.icon_name = name;
            icon.set_style(null);
            console.warn(`Isle weather illustration: ${error.message}`);
        }
    }
    // Calendar remains the owner of play/stop; it restarts after this call if active.
    skyArtwork.set(sky, key);
}
