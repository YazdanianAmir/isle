// SPDX-License-Identifier: GPL-3.0-or-later
// City-local civil date boundaries; legacy forecast client retired.
import GLib from 'gi://GLib';

// Calendar dates are civil dates. Construct the bounds and reference hour in the city's
// zone rather than shifting host midnight or adding 24 hours across DST.
export function cityBounds(day, timezone, referenceHour = 13) {
    const y = day.getFullYear(), m = day.getMonth() + 1, d = day.getDate();
    const start = GLib.DateTime.new(timezone, y, m, d, 0, 0, 0);
    const reference = GLib.DateTime.new(timezone, y, m, d, referenceHour, 0, 0);
    const next = new Date(Date.UTC(y, m - 1, d + 1));
    const end = GLib.DateTime.new(timezone, next.getUTCFullYear(), next.getUTCMonth() + 1, next.getUTCDate(), 0, 0, 0);
    return [start, end, reference].map(t => t.to_unix() * 1000);
}
