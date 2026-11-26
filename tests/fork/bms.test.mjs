// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const extension = new URL('../../gnome-extension/', import.meta.url);
const read = path => readFileSync(new URL(path, extension), 'utf8');
const source = read('src/island.js');

test('the Pill delegates to BMS only after BMS acknowledges the target', () => {
    const start = source.indexOf('    _placeBackdrop() {');
    assert.ok(start >= 0);
    const end = source.indexOf('\n    }', start);
    assert.ok(end > start);
    const method = source.slice(start, end + '\n    }'.length);
    const native = {};
    let blur = native;
    let acknowledged = false;
    let nativePlacements = 0;
    const placeBackdrop = runInNewContext(`({${method}})._placeBackdrop`, {
        Theme: {blur: () => blur}, uiScale: () => 2,
        GLASS_GLOW_REACH: 12, GLASS_CLOSED: 50, GLASS_OPEN: 100,
    });
    const target = {
        get_style() { return this.style; },
        set_style(value) { this.style = value; },
        set_position(x, y) { this.position = [x, y]; },
        set_size(width, height) { this.size = [width, height]; },
        has_style_class_name(name) { return name === 'bms-popup-blurred' && acknowledged; },
    };
    const island = {
        _monitor: {x: 0, y: 0, width: 100},
        _islandX: 0, _islandFraction: 0, _springs: [], _lift: 0, _pillGap: 10,
        _backdropShape: {height: 40, margin: 0, width: 100, room: {width: 100, height: 80}},
        _box: () => ({left: 0, right: 100, gap: 10, top: 10, radius: 40, crown: 0}),
        _bmsTarget: target, localBmsEnabled: true, _bmsActive: false,
        _backdrop: {look: native, set_position() {}, place() { nativePlacements++; }},
    };
    placeBackdrop.call(island);
    assert.equal(target.visible, true);
    assert.deepEqual(target.position, [0, 10]);
    assert.deepEqual(target.size, [100, 30]);
    assert.equal(target.style, 'border-radius: 7.50px;');
    assert.equal(island._backdrop.look, native);
    assert.equal(nativePlacements, 1);

    acknowledged = true;
    placeBackdrop.call(island);
    assert.equal(island._bmsActive, true);
    assert.equal(island._backdrop.look, null);
    assert.equal(nativePlacements, 1);

    acknowledged = false;
    placeBackdrop.call(island);
    assert.equal(island._bmsActive, false);
    assert.equal(island._backdrop.look, native);
    assert.equal(nativePlacements, 2);

    acknowledged = true;
    island._pillGap = null;
    placeBackdrop.call(island);
    assert.equal(target.visible, false);
    assert.equal(island._backdrop.look, native);

    island._pillGap = 10;
    island.localBmsEnabled = false;
    placeBackdrop.call(island);
    assert.equal(target.visible, false);
    assert.equal(island._backdrop.look, native);

    island.localBmsEnabled = true;
    blur = null;
    placeBackdrop.call(island);
    assert.equal(target.visible, false);
    assert.equal(island._bmsActive, false);
});

test('the BMS integration is wired to the island and preferences', () => {
    assert.match(source, /bms-popup-blur-target bms-redraw-blur-instant/);
    assert.match(source, /this\._bmsTarget\.connect\('notify::style-class'/);
    assert.match(read('src/controller.js'), /island\.localBmsEnabled = this\._settings\.get_boolean\('local-bms'\)/);
    assert.match(read('prefs.js'), /toggle\('local-bms'/);
    assert.match(read('schemas/org.gnome.shell.extensions.isle.gschema.xml'),
        /<key name="local-bms" type="b">\s*<default>true<\/default>/);
});
