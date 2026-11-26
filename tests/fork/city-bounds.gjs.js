// SPDX-License-Identifier: GPL-3.0-or-later
import GLib from 'gi://GLib';
import {cityBounds} from '../../gnome-extension/src/cityWeather.js';

const zone = GLib.TimeZone.new_identifier('Europe/Bucharest');
const hour = 60 * 60 * 1000;
const cases = [
    {month: 3, day: 29, length: 23, afternoon: 12},
    {month: 10, day: 25, length: 25, afternoon: 14},
    {month: 11, day: 26, length: 24, afternoon: 13},
];
for (const {month, day, length, afternoon} of cases) {
    const [start, end, local13] = cityBounds(new Date(2026, month - 1, day), zone);
    if (end - start !== length * hour || local13 - start !== afternoon * hour)
        throw new Error(`Wrong city-local bounds for 2026-${month}-${day}`);
}
print('PASS: city-local dates follow spring and autumn clock changes.');
