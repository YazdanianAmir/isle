// SPDX-License-Identifier: GPL-3.0-or-later
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {afterEach, test} from 'node:test';
import vm from 'node:vm';

function loadModule(module, bindings, globals) {
    const url = new URL(`../../gnome-extension/src/${module}.js`, import.meta.url);
    const source = readFileSync(url, 'utf8').replace(/^import .*;\n/gm, '').replace(/^export /gm, '');
    return vm.runInNewContext(`${source}\n${bindings}`, globals);
}

class Actor {
    constructor(props = {}) {
        Object.assign(this, props);
        this.children = [];
        this.signals = new Map();
        this.classes = new Set();
    }

    add_child(child) { this.children.push(child); }
    connect(name, callback) {
        this.signals.set(name, callback);
        return name;
    }
    disconnect(name) { this.signals.delete(name); }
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
const Playback = loadModule('playback', '({hasTrack, isPlaying, playerApp})', {});
const Alerts = loadModule('alerts',
    '({track, system, capsLock, notification, notificationsSummary, deferWhilePinned, agentAsks, stopWatching})', {
        Playback, LOW_BATTERY: 20, deviceIcon: name => name, notificationIcon: () => null, plainBody: item => item.body,
    });
afterEach(() => Alerts.stopWatching());
const ExpandedView = loadModule('expanded', 'ExpandedView', {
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
    const pages = ['music', 'weather', 'calendar', 'shelf', 'notifications'].map(name => new Actor({name, available: true}));
    const view = new ExpandedView({
        _pages: pages, _index: 0, _active: true, _buildTabs: () => new Actor(),
        _daemon: {state: {}}, _settings: {get_boolean: () => false}, _privacy: {}, _call: {},
        _endOpenWarm: noop, _syncTabs: noop, _syncWidth: noop, syncHeight: noop, _stopRecordingTick: noop,
    });
    // Controller wiring and view methods are real. Actor construction stands in for GNOME Shell.
    Object.defineProperty(view, 'order', {writable: true});
    view._buildHeader();
    const Controller = loadModule('controller', 'Controller', {
        ExpandedView: class { constructor() { return view; } },
        Alerts, Playback,
    });
    const pending = new Map();
    const shown = [];
    const controller = Object.assign(Object.create(Controller.prototype), {
        _presentation: 'expanded', _expandWanted: true, _pinned: false, _queue: [], _viewsWarm: true,
        _island: {hovered: true, visible: true},
        _shelfHelper: {containsPointer: () => false, prepare: noop, sync: noop},
        _tabOrder: () => [], _syncTint: noop,
        _daemon: view._daemon, _privacy: {}, _notifications: {dnd: false},
        _settings: {get_boolean: key => key === 'track-peek' || key === 'alert-network'},
        _later: (name, _ms, callback) => pending.set(name, callback),
        _cancel: name => pending.delete(name),
        _setKeyboard(wanted) { this._keyboardGrab = wanted; },
        _render() { this._presentation = this._expandWanted ? 'expanded' : this._alert ? 'peek' : 'compact'; },
        _showAlert(alert) {
            shown.push(alert);
            this._alert = alert;
            this._render();
        },
    });
    controller._expanded = controller._buildExpanded(pages);
    return {controller, view, pin: view._pinButton, pending, shown};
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

test('explicit closing clears the pin before reopening', () => {
    const {controller, pin} = setup();
    pin.emit('clicked');
    controller.collapse();
    controller.expand('music');
    assert.equal(pin.icon, 'isle-pin');
    assert.equal(controller._pinned, false);
});

function playTrack(controller, title) {
    controller._daemon.state.nowPlaying = {available: true, status: 'Playing', title, artist: 'Test artist'};
    controller._onNowPlaying();
}

function notification(controller, title, {isTransient = false, urgent = false} = {}) {
    const item = Object.assign(new Actor(), {title, body: title, isTransient});
    return Alerts.notification(item, urgent, {
        onShown: noop, onSeen: noop, onWithdrawn: key => controller._withdrawAlert(key),
    });
}

test('consecutive songs and short system alerts leave a pinned page open without replay', () => {
    const {controller, view, pin, pending, shown} = setup();
    playTrack(controller, 'Queued before pinning');
    assert.equal(controller._queue.length, 1);
    view.showPage('weather', {animate: false});
    pin.emit('clicked');
    controller._island.hovered = false;

    for (const title of ['First skip', 'Second skip', 'Third skip']) {
        playTrack(controller, title);
        assert.equal(controller._lastTrack, `${title}\u001fTest artist`);
        assert.equal(controller._expandWanted, true);
        assert.equal(controller._presentation, 'expanded');
        assert.equal(view.page.name, 'weather');
        assert.equal(pin.icon, 'isle-pin-fill');
    }
    controller._postSystemAlert(Alerts.system({kind: 'network', connected: false}), 'network');
    controller._post(Alerts.capsLock(true));
    controller._post(notification(controller, 'Screenshot taken', {isTransient: true}));
    assert.equal(controller._queue.length, 0);
    assert.equal(shown.length, 0);

    pin.emit('clicked');
    pending.get('collapse')();
    assert.equal(controller._presentation, 'compact');
    assert.equal(shown.length, 0);
    controller._onNowPlaying();
    assert.equal(shown.length, 0);
    playTrack(controller, 'New after unpinning');
    assert.equal(shown.length, 1);
    assert.equal(shown[0].title, 'New after unpinning');
});

test('a laptop battery warning queued before pinning is checked against current power state', () => {
    const cases = [
        {battery: {percent: 10, plugged: true}, status: {kind: 'power', percent: 10, plugged: true}},
        {battery: {percent: 100, plugged: true}, status: {kind: 'battery_full'}},
        {battery: {percent: 40, plugged: false}},
        {battery: {percent: 5, plugged: false}, expected: '5%'},
    ];
    for (const {battery, status, expected} of cases) {
        const {controller, view, pin, shown} = setup();
        controller._settings.get_boolean = key => key === 'alert-power';
        controller._daemon.state.system = {battery: {percent: 10, plugged: false}};
        controller._postSystemAlert(Alerts.system({kind: 'battery_low', percent: 10}), 'power', true);
        assert.equal(controller._queue.length, 1);
        view.showPage('weather', {animate: false});
        pin.emit('clicked');
        controller._island.hovered = false;

        controller._daemon.state.system = {battery};
        if (status)
            controller._postSystemAlert(Alerts.system(status), 'power');
        controller._collapseUnlessHeld();
        assert.equal(controller._pinned, true);
        assert.equal(controller._expandWanted, true);
        assert.equal(view.page.name, 'weather');
        assert.equal(shown.length, 0);

        pin.emit('clicked');
        controller.collapse();
        assert.equal(shown.length, expected ? 1 : 0);
        assert.equal(shown[0]?.value, expected);
    }
});

test('Bluetooth warnings queued while pinned use the latest reading of each connected device', () => {
    const {controller, view, pin, shown} = setup();
    controller._settings.get_boolean = key => key === 'alert-bluetooth' || key === 'alert-bluetooth-battery';
    const mouse = {path: '/mouse', name: 'Mouse', icon: 'input-mouse', battery: 10};
    const headset = {path: '/headset', name: 'Headset', icon: 'audio-headset', battery: 10};
    const keyboard = {path: '/keyboard', name: 'Keyboard', icon: 'input-keyboard', battery: 10};
    controller._daemon.state.system = {bluetooth: [mouse, headset, keyboard]};
    view.showPage('calendar', {animate: false});
    pin.emit('clicked');
    for (const device of [mouse, headset, keyboard])
        controller._postSystemAlert(Alerts.system({kind: 'bluetooth_low', device}), 'bluetooth-battery', true);
    controller._daemon.state.system = {bluetooth: [headset, keyboard]};
    controller._postSystemAlert(Alerts.system({kind: 'bluetooth', connected: false, device: mouse}), 'bluetooth');
    assert.equal(controller._pinned, true);
    assert.equal(controller._expandWanted, true);
    assert.equal(view.page.name, 'calendar');
    assert.equal(shown.length, 0);

    pin.emit('clicked');
    controller._daemon.state.system = {bluetooth: [{...headset, battery: 80}, {...keyboard, battery: 6}]};
    controller.collapse();
    assert.equal(shown.length, 1);
    assert.equal(shown[0].title, 'Keyboard');
    assert.equal(shown[0].value, '6%');
    assert.equal(controller._queue.length, 0);
});

test('a battery warning that never waited behind the pin uses its original reading', () => {
    const {controller, shown} = setup();
    controller._post(Alerts.system({kind: 'battery_low', percent: 10}));
    controller._daemon.state.system = {battery: {percent: 9, plugged: false}};
    controller.collapse();
    assert.equal(shown.length, 1);
    assert.equal(shown[0].value, '10%');
});

test('queued notifications leave the pin and active page intact and are revalidated on close', () => {
    const {controller, view, pin, shown} = setup();
    for (const title of ['First message', 'Second message', 'Third message'])
        controller._post(notification(controller, title));
    controller._post(notification(controller, 'Temporary message', {isTransient: true}));
    assert.equal(controller._queue[0].items.size, 4);

    view.showPage('calendar', {animate: false});
    pin.emit('clicked');
    assert.equal(controller._queue[0].items.size, 3);
    const another = notification(controller, 'Received while pinned');
    controller._post(another);
    const summary = controller._queue[0];
    assert.equal(summary.items.size, 4);
    assert.ok(summary.items.has(another.item));
    const withdrawn = notification(controller, 'Withdrawn', {urgent: true});
    controller._post(withdrawn);
    controller._island.hovered = false;
    const urgent = notification(controller, 'Urgent message', {urgent: true, isTransient: true});
    controller._post(urgent);
    controller._collapseUnlessHeld();
    controller._nextAlert();
    assert.equal(controller._pinned, true);
    assert.equal(controller._presentation, 'expanded');
    assert.equal(view.page.name, 'calendar');
    assert.equal(controller._queue.length, 3);
    assert.equal(shown.length, 0);

    withdrawn.item.emit('destroy');
    const oldItem = summary.items.values().next().value;
    oldItem.emit('destroy');
    assert.equal(oldItem.signals.has('destroy'), false);
    const prunedSummary = controller._queue[0];
    assert.equal(prunedSummary.items.has(oldItem), false);
    assert.equal(prunedSummary.items.size, 3);
    prunedSummary.items.values().next().value.acknowledged = true;
    pin.emit('clicked');
    assert.equal(shown.length, 0);
    assert.equal(controller._presentation, 'expanded');
    controller.collapse();
    assert.equal(shown[0].title, '2 new notifications');
    controller._dismissAlert(true);
    assert.equal(shown[1], urgent);
    assert.equal(controller._queue.length, 0);
    assert.equal(controller._pinned, false);
});

test('pinning hands waiting and new agent prompts back to their terminals', () => {
    const {controller, pin, shown} = setup();
    const resolutions = [];
    controller._daemon.call = (...args) => resolutions.push(args);
    controller._settings.get_boolean = key => key === 'agent-alerts-codex';
    controller._agentWindow = () => null;
    controller._askedAt = new Map();

    controller._onAgentAsking({provider: 'codex', session: 'test', id: 'before'});
    assert.equal(controller._queue.length, 1);
    pin.emit('clicked');
    controller._onAgentAsking({provider: 'codex', session: 'test', id: 'after'});

    assert.deepEqual(resolutions, [['agents', 'Resolve', 'before', ''], ['agents', 'Resolve', 'after', '']]);
    assert.equal(controller._queue.length, 0);
    assert.equal(controller._pinned, true);
    assert.equal(controller._expandWanted, true);
    assert.equal(shown.length, 0);
});

test('fullscreen hiding closes a pinned page and holds queued alerts until visible', () => {
    const {controller, pin, shown} = setup();
    pin.emit('clicked');
    const alert = notification(controller, 'While pinned');
    controller._post(alert);
    controller._island.visible = false;
    controller._onHidden();
    assert.equal(controller._pinned, false);
    assert.equal(controller._presentation, 'compact');
    assert.equal(shown.length, 0);
    controller._island.visible = true;
    controller._nextAlert();
    assert.equal(shown[0], alert);
});

test('a late alert can neither show nor queue once teardown has begun', () => {
    const {controller, shown} = setup();
    controller.collapse();
    controller._destroying = true;
    playTrack(controller, 'Late song');
    assert.equal(controller._presentation, 'compact');
    assert.equal(controller._queue.length, 0);
    assert.equal(shown.length, 0);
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
