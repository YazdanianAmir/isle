// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';

const extension = new URL('../../gnome-extension/', import.meta.url);
const read = path => readFileSync(new URL(path, extension), 'utf8');

test('Calendar typography uses static point sizes and retains the six-week layout', () => {
    const css = read('stylesheet.css');
    assert.match(css, /#isleIsland \.isle-calendar \.isle-cal-weekday \{ font-size: 9\.27000pt;/);
    assert.match(css, /#isleIsland \.isle-calendar \.isle-cal-tall\.isle-cal-six-weeks \.isle-cal-day \{ font-size: 10\.81500pt; width: 25px; height: 25px/);
    assert.doesNotMatch(read('src/localSettings.js'), /LiveFont|fontCss|local-font-factor|dir_make_tmp|load_stylesheet/);
    assert.doesNotMatch(read('src/controller.js'), /LiveFont|_localFont/);
    assert.doesNotMatch(read('prefs.js'), /local-font-factor|Isle font multiplier/);
});
