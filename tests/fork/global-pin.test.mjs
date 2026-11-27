// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

function loadClass(module, name, globals) {
    const url = new URL(`../../gnome-extension/src/${module}.js`, import.meta.url);
    const source = readFileSync(url, 'utf8').replace(/^import .*;\n/gm, '').replace(/^export /gm, '');
    return vm.runInNewContext(`${source}\n${name}`, globals);
}

class Actor {
    constructor(props = {}) {
        Object.assign(this, props);
        this.children = [];
        this.signals = new Map();
        this.classes = new Set();
    }

    add_child(child) { this.children.push(child); }
    connect(name, callback) { this.signals.set(name, callback); }
    emit(name) { this.signals.get(name)?.(this); }
    show() { this.visible = true; }
    hide() { this.visible = false; }
    add_style_class_name(name) { this.classes.add(name); }
    remove_style_class_name(name) { this.classes.delete(name); }
    get_transformed_position() { return [40, 8]; }
    get_transformed_size() { return [23, 23]; }
    get_preferred_width() { return [68, 68]; }
    has_key_focus() { return false; }
    set_position() {}
    setActive() {}
    remove_all_transitions() {}
    update() {}

    connectObject(...handlers) {
        for (let i = 0; i < handlers.length - 1; i += 2)
            this.connect(handlers[i], handlers[i + 1]);
    }
}

const noop = () => {};
const ExpandedView = loadClass('expanded', 'ExpandedView', {
    GObject: {registerClass: (_meta, klass) => klass, TYPE_DOUBLE: 0},
    St: {Widget: Actor, BoxLayout: Actor, Button: Actor},
    Clutter: {BinLayout: class {}, ActorAlign: {}},
    Bars: Actor, PrivacyDots: Actor, RecordingDot: Actor, Ring: Actor,
    Main: {layoutManager: {
        addTopChrome(tooltip, params) {
            assert.equal(params, undefined, 'GNOME Shell 51 on Wayland rejects X11 chrome options');
            assert.equal(tooltip.reactive, false);
        },
    }},
    global: {stage: {width: 600}},
    iconButton: (icon, _style, callback, {accessibleName}) => {
        const button = new Actor({icon, accessible_name: accessibleName, child: new Actor()});
        button.connect('clicked', callback);
        return button;
    },
    label: (text, _style, props) => new Actor({text, ...props}),
    setButtonIcon: (button, icon) => { button.icon = icon; },
    Playback: {showsClosed: Boolean, isPlaying: Boolean},
    isWayland: () => true,
    px: value => value,
    slideBy: noop,
});

function setup() {
    const pages = ['music', 'weather', 'calendar', 'shelf'].map(name => new Actor({name, available: true}));
    const view = new ExpandedView({
        _pages: pages, _index: 0, _active: true, _buildTabs: () => new Actor(),
        _daemon: {state: {}}, _settings: {get_boolean: () => false}, _privacy: {}, _call: {},
        _endOpenWarm: noop, _syncTabs: noop, _syncWidth: noop, syncHeight: noop, _stopRecordingTick: noop,
    });
    // Controller wiring and view methods are real. Actor construction stands in for GNOME Shell.
    Object.defineProperty(view, 'order', {writable: true});
    view._buildHeader();
    const Controller = loadClass('controller', 'Controller', {
        ExpandedView: class { constructor() { return view; } },
    });
    const pending = new Map();
    const controller = Object.assign(Object.create(Controller.prototype), {
        _presentation: 'expanded', _expandWanted: true, _pinned: false, _queue: [], _viewsWarm: true,
        _island: {hovered: true, visible: true},
        _shelfHelper: {containsPointer: () => false, prepare: noop, sync: noop},
        _tabOrder: () => [], _syncTint: noop,
        _later: (name, _ms, callback) => pending.set(name, callback),
        _cancel: name => pending.delete(name),
        _setKeyboard(wanted) { this._keyboardGrab = wanted; },
        _nextAlert: noop, _dismissAlert: noop, _render: noop, _shelveAlert: noop,
    });
    controller._expanded = controller._buildExpanded(pages);
    return {controller, view, pin: view._pinButton, pending};
}

test('the global pin survives tab and Weather layout changes and unpin resumes pointer dismissal', () => {
    const {controller, view, pin, pending} = setup();
    controller._keyboardGrab = true;
    pin.emit('clicked');
    assert.equal(controller._keyboardGrab, false);
    assert.equal(pin.icon, 'isle-pin-fill');
    assert.equal(pin.accessible_name, 'Unpin Isle');
    assert.equal(view._pinTooltip.text, 'Unpin Isle');
    assert.ok(pin.classes.has('on'));

    controller._island.hovered = false;
    for (const name of ['weather', 'calendar', 'shelf', 'music']) {
        view.showPage(name, {animate: false});
        assert.equal(view.page.name, name);
        if (name === 'weather') {
            // Dashboard expansion and collapse notify the host through the same size signals.
            for (const height of [580, 150]) {
                view.page.pageHeight = height;
                view.emit('width-changed');
                view.emit('height-changed');
                controller._collapseUnlessHeld();
                assert.equal(controller._expandWanted, true);
            }
        }
        controller._collapseUnlessHeld();
        assert.equal(controller._expandWanted, true);
    }
    pin.emit('clicked');
    assert.equal(pin.icon, 'isle-pin');
    assert.equal(pin.accessible_name, 'Pin Isle');
    assert.equal(view._pinTooltip.text, 'Pin Isle');
    assert.ok(!pin.classes.has('on'));
    pending.get('collapse')();
    assert.equal(controller._expandWanted, false);
});

test('explicit closing clears the pin before reopening, and alerts retain priority', () => {
    const {controller, pin} = setup();
    pin.emit('clicked');
    controller.collapse();
    controller.expand('music');
    assert.equal(pin.icon, 'isle-pin');
    assert.equal(controller._pinned, false);

    pin.emit('clicked');
    controller._island.hovered = false;
    controller._post({transient: true});
    assert.equal(controller._expandWanted, true);
    const alert = {transient: false};
    controller._showAlert = shown => assert.equal(shown, alert);
    controller._post(alert);
    assert.equal(controller._expandWanted, false);
    assert.equal(pin.icon, 'isle-pin');
});

test('the header keeps one pin before the audio indicator as playback visibility changes', () => {
    const {view, pin} = setup();
    const bars = view._headerBars;
    const children = view._status.children;
    assert.equal(children.indexOf(pin) + 1, children.indexOf(bars));
    for (const playing of [true, false, true]) {
        view._daemon.state.nowPlaying = playing ? {} : null;
        view._updateHeader();
        assert.equal(bars.visible, playing);
        assert.equal(children.filter(child => child === pin).length, 1);
    }
    pin.mapped = pin.hover = true;
    pin.emit('notify::hover');
    assert.equal(view._pinTooltip.visible, true);
    pin.mapped = false;
    pin.emit('notify::mapped');
    assert.equal(view._pinTooltip.visible, false);
});
