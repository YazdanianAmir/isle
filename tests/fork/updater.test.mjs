// SPDX-License-Identifier: GPL-3.0-or-later

import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

import {UPSTREAM_UPDATES_ENABLED} from '../../gnome-extension/src/updatePolicy.js';

const extension = new URL('../../gnome-extension/', import.meta.url);
const read = path => readFileSync(new URL(path, extension), 'utf8');
const controller = read('src/controller.js');
const prefs = read('prefs.js');

function extract(source, pattern) {
    const match = source.match(pattern);
    assert.ok(match, String(pattern));
    return match[0];
}

function method(source, signature) {
    const start = source.indexOf(signature);
    assert.ok(start >= 0, signature);
    const end = source.indexOf('\n    }', start);
    assert.ok(end > start, signature);
    return source.slice(start, end + '\n    }'.length);
}

test('the fork suppresses release checks and alerts across daemon reconnects without touching saved settings', async () => {
    const requests = [];
    const warnings = [];
    const proxy = new EventEmitter();
    proxy.connect = proxy.on.bind(proxy);
    proxy.g_name_owner = ':1.10';
    proxy.Latest = '99.0.0';
    // Exercise both an older owner without Updates1.SetEnabled and a compatible new owner.
    proxy.SetEnabledRemote = (enabled, complete) => {
        requests.push([proxy.g_name_owner, enabled]);
        const error = proxy.g_name_owner === ':1.10' ? 'org.freedesktop.DBus.Error.UnknownMethod' : null;
        queueMicrotask(() => complete([], error));
    };

    class ShellEventEmitter extends EventEmitter {
        connect(name, handler) { this.on(name, (...args) => handler(this, ...args)); }
    }
    const daemonSource = read('src/daemon.js').replace(/^import .*;$/gm, '').replace('export class', 'class');
    const daemon = runInNewContext(`${daemonSource}
    const daemon = Object.setPrototypeOf(new Signals.EventEmitter(), Daemon.prototype);
    Object.assign(daemon, {state: {}, _raw: {}, _proxies: {}, _inFlight: new Map()});
    daemon.hold();
    daemon._connect('updates', INTERFACES.updates.xml, INTERFACES.updates.properties);
    daemon;`, {
        Signals: {EventEmitter: ShellEventEmitter},
        Gio: {
            DBus: {session: {}},
            DBusProxy: {makeProxyWrapper: () => function (_bus, _name, _path, ready) { ready(proxy); }},
            DBusProxyFlags: {DO_NOT_AUTO_START_AT_CONSTRUCTION: 0},
            DBusError: {get_remote_error: error => error},
        },
        console: {warn: message => warnings.push(message)},
    });

    const wire = runInNewContext(`(function () {
        const daemon = this._daemon;
        ${extract(controller, /daemon\.connect\('appeared',.*?\n        \}\);/s)}
        ${extract(controller, /daemon\.connect\('changed', \(_daemon, key\) => \{\n *if \(key === 'updates'\).*?\n        \}\);/s)}
        ${extract(controller, /        if \(UPSTREAM_UPDATES_ENABLED\)\n *this\._settingsChanged\.push\(this\._settings\.connect\('changed::check-updates'.*?;\n/)}
    })`, {UPSTREAM_UPDATES_ENABLED});
    const updateMethods = runInNewContext(`({
        ${method(controller, '    _syncUpdates() {')},
        ${method(controller, '    _onLatest() {')}
    })`, {UPSTREAM_UPDATES_ENABLED});
    const settings = new Map([['check-updates', true], ['update-shown', '1.7.3'], ['prefs-page', '']]);
    const notifications = [];
    const settingConnections = [];
    const island = Object.assign(updateMethods, {
        _daemon: daemon,
        _settings: {
            get_boolean: key => settings.get(key),
            get_string: key => settings.get(key),
            set_string: (key, value) => settings.set(key, value),
            connect: signal => settingConnections.push(signal),
        },
        _settingsChanged: [],
        _notifications: {dnd: false},
        _post: alert => notifications.push(alert),
    });

    wire.call(island);
    assert.deepEqual(requests, []);
    daemon.release();
    proxy.g_name_owner = null;
    proxy.Latest = null;
    proxy.emit('notify::g-name-owner');
    proxy.g_name_owner = ':1.11';
    proxy.Latest = '99.0.1';
    proxy.emit('notify::g-name-owner');

    assert.deepEqual(requests, [[':1.10', false], [':1.11', false]]);
    assert.equal(daemon.state.updates, '99.0.1');
    assert.deepEqual(settingConnections, []);
    assert.deepEqual([...settings], [['check-updates', true], ['update-shown', '1.7.3'], ['prefs-page', '']]);
    assert.deepEqual(notifications, []);
    await Promise.resolve();
    assert.deepEqual(warnings, []);
});

test('About displays the fork update status with no updater controls or watchers', () => {
    class Widget {
        constructor(properties) { Object.assign(this, properties); }
        rows = [];
        add(row) { this.rows.push(row); }
        add_suffix() {}
        connect() {}
    }
    const aboutPage = runInNewContext(`({${method(prefs, '    _aboutPage(settings, window) {')}})._aboutPage`, {
        UPSTREAM_UPDATES_ENABLED,
        Adw: {PreferencesPage: Widget, PreferencesGroup: Widget, ActionRow: Widget},
        Gtk: {Image: Widget},
        updateRows() { assert.fail('About must not construct the upstream updater'); },
    });
    const page = aboutPage.call({metadata: {'version-name': '1.7.3'}}, {}, {});
    const status = page.rows[0].rows[0];
    assert.equal(status.title, 'Updates are disabled for this fork');
    assert.equal(status.activatable, false);
    assert.equal(page.rows[0].rows[1].title, 'Upstream Isle');
});
