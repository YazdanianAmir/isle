// SPDX-License-Identifier: GPL-3.0-or-later
import GLib from 'gi://GLib';
import {cityBounds} from '../../gnome-extension/src/cityWeather.js';
import {setClockFormat, timeOfDay} from '../../gnome-extension/src/format.js';
import {dayEvents, solarPosition, lunarPosition} from '../../gnome-extension/src/weatherAstronomy.js';

const zone = GLib.TimeZone.new_identifier('Europe/Bucharest');
const hour = 60 * 60 * 1000;
const cases = [
    {month: 3, day: 29, length: 23, afternoon: 12},
    {month: 10, day: 25, length: 25, afternoon: 14},
    {month: 11, day: 26, length: 24, afternoon: 13},
];
for (const {month, day, length, afternoon} of cases) {
    const date = new Date(2026, month - 1, day);
    const [start, end, local13] = cityBounds(date, zone);
    if (end - start !== length * hour || local13 - start !== afternoon * hour)
        throw new Error(`Wrong city-local bounds for 2026-${month}-${day}`);
    const [noonStart, noonEnd, noon] = cityBounds(date, zone, 12);
    if (noonStart !== start || noonEnd !== end || noon - start !== (afternoon - 1) * hour)
        throw new Error(`Wrong city-local noon for 2026-${month}-${day}`);
    const {solar, sun, lunar, moon} = dayEvents([44.43, 26.1], [start, end]);
    if (solar.samples.length !== length * 6 + 1 || !(sun.rise > start && sun.set < end))
        throw new Error(`Wrong solar trajectory bounds for 2026-${month}-${day}`);
    const position = solarPosition(solar, local13);
    if (position.progress !== afternoon / length || !position.isDay || solarPosition(solar, end) !== null)
        throw new Error(`Wrong solar marker for 2026-${month}-${day}`);
    const lunarMarker = lunarPosition(lunar, local13);
    if (lunar.start !== start || lunar.end !== end || lunar.samples.length !== length * 6 + 1 ||
        Object.values(moon).some(time => time !== null && !(time >= start && time < end)))
        throw new Error(`Wrong lunar trajectory bounds for 2026-${month}-${day}`);
    if (lunarMarker.progress !== afternoon / length || lunarMarker.elevation !== lunar.samples[afternoon * 6] ||
        lunarPosition(lunar, end) !== null)
        throw new Error(`Wrong lunar marker for 2026-${month}-${day}`);
}
setClockFormat('24h');
for (const [month, day, before, after] of [[2, 29, '02:59', '04:00'], [9, 25, '03:59', '03:00']]) {
    for (const [hour, minute, expected] of [[0, 59, before], [1, 0, after]]) {
        const instant = GLib.DateTime.new_from_unix_utc(Date.UTC(2026, month, day, hour, minute) / 1000);
        const shown = timeOfDay(instant.to_timezone(zone));
        if (shown !== expected)
            throw new Error(`Expected ${expected} in Bucharest, got ${shown}`);
    }
}
print('PASS: city-local times, day bounds, and Sun and Moon trajectories follow spring and autumn clock changes.');
