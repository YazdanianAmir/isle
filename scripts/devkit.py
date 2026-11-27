#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage this checkout and supervise the private GNOME Shell Devkit session.
Not a security sandbox: host files, GPU, network and system bus remain available.
"""
import argparse
import ast
import configparser
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import socket as unix_socket
import stat
import subprocess
import sys
import tempfile
import time
from xml.sax.saxutils import escape

HOST_DISPLAY = 'isle-host-wayland'
NESTED_DISPLAY = 'wayland-isle-devkit'
PIPEWIRE_SOCKET = 'pipewire-0'
PIPEWIRE_CONFIG = Path('/usr/share/pipewire/pipewire.conf')
WIREPLUMBER_DATA = Path('/usr/share/wireplumber')
PROFILE = 'user-db:isle_devkit\nuser-db:user\n'
ISLE = 'isle@zickrian.github.io'
BMS = 'blur-my-shell@aunetx'
ISLE_DAEMON = 'io.github.zickrian.isle.Daemon'
PROJECT = Path(__file__).resolve().parents[1]
WEATHER_SCENARIO = 'ISLE_DEVKIT_WEATHER_SCENARIO'
WEATHER_FIXTURES = Path('tests/fork/fixtures/weather')
# Host activation endpoints must not leak into the private D-Bus session.
REMOVE = ('DBUS_SESSION_BUS_ADDRESS', 'DBUS_SESSION_BUS_PID', 'DBUS_STARTER_ADDRESS',
          'DBUS_STARTER_BUS_TYPE', 'DBUS_SESSION_BUS_WINDOWID', 'SYSTEMD_BUS_ADDRESS',
          'SYSTEMD_BUS_TIMEOUT', 'SYSTEMD_PAGER', 'SYSTEMD_INVOCATION_ID', 'INVOCATION_ID',
          'NOTIFY_SOCKET', 'LISTEN_PID', 'LISTEN_FDS', 'LISTEN_FDNAMES',
          'DISPLAY', 'XAUTHORITY', 'WAYLAND_SOCKET', 'SESSION_MANAGER',
          'GNOME_DESKTOP_SESSION_ID', 'XDG_SESSION_ID', 'XDG_ACTIVATION_TOKEN',
          'DESKTOP_STARTUP_ID', 'SSH_AUTH_SOCK', 'GPG_AGENT_INFO', 'PULSE_SERVER',
          'PIPEWIRE_REMOTE', 'AT_SPI_BUS_ADDRESS', 'GTK_INSPECTOR_DISPLAY', 'BASH_ENV', 'ENV',
          WEATHER_SCENARIO)


def socket_at(path):
    try:
        return stat.S_ISSOCK(path.stat().st_mode)
    except FileNotFoundError:
        return False


def host_runtime(env, uid):
    runtime = Path('/run/user') / str(uid)
    if env.get('XDG_RUNTIME_DIR') != str(runtime) or not runtime.is_dir():
        raise ValueError('Devkit requires the normal /run/user/<uid> Wayland session.')
    info = runtime.stat()
    if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError('Unexpected host runtime directory ownership or mode.')
    display = env.get('WAYLAND_DISPLAY')
    if not display or env.get('WAYLAND_SOCKET'):
        raise ValueError('Launch Devkit from the regular host Wayland terminal.')
    socket = runtime / display
    if socket.parent != runtime or socket.is_symlink() or not socket_at(socket):
        raise ValueError('Expected the host Wayland socket inside its runtime directory.')
    return runtime, socket


def child_env(env, profile):
    result = {key: value for key, value in env.items() if key not in REMOVE and not key.startswith(('PIPEWIRE_', 'WIREPLUMBER_')) and key not in ('PULSE_RUNTIME_PATH', 'PULSE_COOKIE', 'PULSE_CLIENTCONFIG')}
    result.update(DCONF_PROFILE=str(profile), WAYLAND_DISPLAY=HOST_DISPLAY,
                  XDG_SESSION_TYPE='wayland', GDK_BACKEND='wayland',
                  ISLE_DEVKIT_PRIVATE='1', HISTFILE='/dev/null', TMPDIR='/tmp',
                  GIO_USE_VFS='local', GVFS_DISABLE_FUSE='1',
                  GTK_A11Y='none', ADW_DISABLE_PORTAL='1', GTK_USE_PORTAL='0')
    result.update(PIPEWIRE_RUNTIME_DIR=env['XDG_RUNTIME_DIR'], PIPEWIRE_REMOTE=PIPEWIRE_SOCKET)
    result.setdefault('SHELL_DEBUG', 'backtrace-warnings')
    result.setdefault('G_MESSAGES_DEBUG', 'libmutter GNOME Shell')
    return result


def portal_service(name):
    return (name.startswith(('org.freedesktop.portal.', 'org.freedesktop.impl.portal.', 'org.gtk.vfs.'))
            or name in ('org.freedesktop.systemd1', 'org.freedesktop.Flatpak',
                        'org.gnome.Shell.Extensions.GSConnect'))


def xdg_home(env, name, default):
    configured = Path(env.get(name, ''))
    return configured if configured.is_absolute() else Path(env.get('HOME') or Path.home()) / default


def system_data_dirs(env):
    return (env.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':')


def private_bus_config(private, host_env, output=None):
    """Build a session bus with ordinary activation, except portals and systemd.

    A private document portal cannot mount FUSE reliably in this namespace.
    Never launch a second portal or let it reuse the host's permission store.
    """
    # Keep discovering host services after the child switches to private XDG data.
    roots = [str(xdg_home(host_env, 'XDG_DATA_HOME', '.local/share')), *system_data_dirs(host_env)]
    # The standard session service paths also include these system locations.
    roots.extend(['/usr/local/share', '/usr/share'])
    directories = []
    daemon_exec = None
    for root in dict.fromkeys(roots):
        if not root or not Path(root).is_absolute():
            continue
        source = Path(root) / 'dbus-1/services'
        if not source.is_dir():
            continue
        dest = private / f'bus-services-{len(directories)}'
        dest.mkdir(mode=0o700)
        directories.append(dest)
        for service in sorted(source.glob('*.service')):
            if portal_service(service.stem):
                continue
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                contents = service.read_text()
                parser.read_string(contents)
                name = parser['D-BUS Service']['Name']
            except (OSError, UnicodeError, configparser.Error, KeyError):
                continue
            if not portal_service(name):
                # Copy the inspected file, not a mutable symlink.
                (dest / service.name).write_text(contents)
                if name == ISLE_DAEMON and daemon_exec is None:
                    daemon_exec = parser['D-BUS Service'].get('Exec', '').strip()
    if output is not None:
        if daemon_exec:
            print('Isle daemon activation entry copied from the host service directories.', file=output)
        else:
            message = 'Isle daemon has no direct D-Bus activation entry in the host service directories.'
            print(message, file=output)
            print(message, file=sys.stderr, flush=True)
    config = private / 'session.conf'
    service_dirs = ''.join(f'<servicedir>{escape(str(d))}</servicedir>' for d in directories)
    config.write_text('<busconfig><type>session</type><keep_umask/>'
                      '<listen>unix:tmpdir=/tmp</listen><auth>EXTERNAL</auth>'
                      + service_dirs + '<policy context="default">'
                      '<allow send_destination="*" eavesdrop="true"/>'
                      '<allow eavesdrop="true"/><allow own="*"/>'
                      '<deny own_prefix="org.freedesktop.portal"/>'
                      '<deny own_prefix="org.freedesktop.impl.portal"/>'
                      '<deny own="org.freedesktop.systemd1"/>'
                      '<deny own_prefix="org.gtk.vfs"/>'
                      '<deny own="org.freedesktop.Flatpak"/>'
                      '<deny own="org.gnome.Shell.Extensions.GSConnect"/>'
                      '</policy></busconfig>')
    return config


def stage_extension(source, staged, output):
    shutil.copytree(source, staged, ignore=shutil.ignore_patterns('gschemas.compiled'))
    metadata = json.loads((staged / 'metadata.json').read_text())
    if not isinstance(metadata, dict) or metadata.get('uuid') != ISLE or not (staged / 'extension.js').is_file():
        raise ValueError(f'Expected the Isle extension source at {source}.')

    schemas = staged / 'schemas'
    subprocess.run(['glib-compile-schemas', '--strict', str(schemas)], check=True,
                   timeout=15, stdout=output, stderr=subprocess.STDOUT)
    if not (schemas / 'gschemas.compiled').is_file():
        raise ValueError(f'No compiled schemas were produced for {source}.')
    print(f'Devkit source: {source}', flush=True)
    print(f'Devkit source: {source}', file=output)
    print(f'Staged Isle source: {staged}', file=output)


def prepare_session(project, private, host_env, output, weather_scenario=None):
    mode = host_env.get('ISLE_DEVKIT_EXTENSIONS', 'default')
    if mode not in ('default', 'isle', 'none'):
        raise ValueError('ISLE_DEVKIT_EXTENSIONS must be default, isle or none.')

    host_data = xdg_home(host_env, 'XDG_DATA_HOME', '.local/share')
    host_config = xdg_home(host_env, 'XDG_CONFIG_HOME', '.config')
    profile = private / 'devkit-dconf-profile'
    profile.write_text(PROFILE)
    env = child_env(host_env, profile)
    for name in ('DATA', 'CONFIG', 'CACHE', 'STATE'):
        directory = private / name.lower()
        directory.mkdir()
        env[f'XDG_{name}_HOME'] = str(directory)
    env['GSETTINGS_BACKEND'] = 'dconf'

    relative_extensions = Path('gnome-shell/extensions')
    extensions = private / 'data' / relative_extensions
    extensions.mkdir(parents=True)
    stage_extension(project / 'gnome-extension', extensions / ISLE, output)
    if weather_scenario is not None:
        fixture = project / WEATHER_FIXTURES / f'{weather_scenario}.json'
        try:
            shutil.copyfile(fixture, private / 'data/isle-weather-fixture.json')
        except OSError as error:
            raise ValueError(f'Cannot stage Weather scenario {weather_scenario}: {error}') from error
        env[WEATHER_SCENARIO] = weather_scenario
        print(f'Devkit Weather scenario: {weather_scenario}', file=output)

    # Snapshot the default host database. Both profile layers now resolve
    # inside the disposable XDG_CONFIG_HOME.
    host_database = host_config / 'dconf/user'
    if host_database.exists():
        database = private / 'config/dconf/user'
        database.parent.mkdir()
        shutil.copyfile(host_database, database)
    raw = subprocess.check_output(['gsettings', 'get', 'org.gnome.shell', 'enabled-extensions'],
                                  env=host_env, text=True, timeout=5).strip()
    host_enabled = ast.literal_eval(raw.removeprefix('@as '))
    if not isinstance(host_enabled, list) or not all(isinstance(x, str) for x in host_enabled):
        raise ValueError('Unexpected host extension list.')
    env['ISLE_DEVKIT_HOST_BMS'] = '1' if BMS in host_enabled else '0'
    if mode == 'default' and BMS in host_enabled:
        user_bms = host_data / relative_extensions / BMS
        if user_bms.is_dir():
            shutil.copytree(user_bms, extensions / BMS)
        elif not any(Path(root).is_absolute() and (Path(root) / relative_extensions / BMS).is_dir()
                     for root in system_data_dirs(host_env)):
            message = 'BMS is enabled on the host, but its extension directory could not be located.'
            print(message, file=output)
            print(message, file=sys.stderr, flush=True)

    private_bus_config(private, host_env, output)
    return env


def sandbox_command(bwrap, runtime, socket, private, script, log):
    # Xwayland uses absolute paths in /tmp. A private mount keeps its
    # display locks and sockets out of the host and other Devkit sessions.
    temporary = Path('/tmp')
    cmd = [bwrap, '--unshare-pid', '--die-with-parent', '--new-session',
           '--bind', '/', '/', '--dev-bind', '/dev', '/dev', '--proc', '/proc',
           '--perms', '01777', '--tmpfs', str(temporary),
           '--bind', str(private), str(private),
           '--bind', str(private), str(runtime),
           '--ro-bind', str(socket), str(runtime / HOST_DISPLAY)]
    # Keep the inner entry point and retained log accessible from a temp checkout.
    for path, option in ((script, '--ro-bind'), (log, '--bind')):
        if path.is_relative_to(temporary):
            cmd.extend((option, str(path), str(path)))
    return cmd + ['--', 'dbus-run-session', '--config-file='+str(private / 'session.conf'),
                  '--', sys.executable, str(script), '--inside', str(log)]


def stop(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def configure_extensions(output):
    # Write only to the private dconf database, never the host user database.
    profile = Path(os.environ['DCONF_PROFILE'])
    if profile.read_text() != PROFILE:
        raise ValueError('Unexpected private dconf profile.')
    schema = 'org.gnome.shell'
    raw = subprocess.check_output(['gsettings', 'get', schema, 'enabled-extensions'],
                                  text=True, timeout=5).strip()
    enabled = ast.literal_eval(raw.removeprefix('@as '))
    if not isinstance(enabled, list) or not all(isinstance(x, str) for x in enabled):
        raise ValueError('Unexpected enabled-extensions setting.')
    mode = os.environ.get('ISLE_DEVKIT_EXTENSIONS', 'default')
    if mode not in ('default', 'isle', 'none'):
        raise ValueError('ISLE_DEVKIT_EXTENSIONS must be default, isle or none.')
    # The host selection is read-only; diagnostic runs must not erase the BMS default.
    bms_enabled = os.environ.get('ISLE_DEVKIT_HOST_BMS')
    include_bms = (BMS in enabled) if bms_enabled is None else bms_enabled == '1'
    selected = [] if mode == 'none' else [ISLE] + ([BMS] if mode == 'default' and include_bms else [])
    for key, value in [('enabled-extensions', repr(selected)),
                       ('disabled-extensions', '@as []'),
                       ('disable-user-extensions', 'true' if mode == 'none' else 'false')]:
        subprocess.run(['gsettings', 'set', schema, key, value],
                       stdout=output, stderr=subprocess.STDOUT, check=True, timeout=5)
    output.write(('Devkit extension selection: '+', '.join(selected)+'\n').encode())


def probe_host_display(runtime):
    # Verify a real connection through the mounted socket, not just its inode.
    try:
        with unix_socket.socket(unix_socket.AF_UNIX, unix_socket.SOCK_STREAM) as connection:
            connection.settimeout(2)
            connection.connect(str(runtime / HOST_DISPLAY))
    except OSError as error:
        raise ValueError(f'Cannot connect to host Wayland through isolated socket: {error}') from error


def start_private_pipewire(runtime, output, *, timeout=10):
    """Start a separate media graph, not the host PipeWire service.

    Use a copy of the distribution config in the disposable runtime, without
    user drop-ins or a second PulseAudio daemon. The separate policy
    manager is started after this socket becomes ready.
    """
    path = runtime / PIPEWIRE_SOCKET
    if path.exists() or path.is_symlink():
        raise ValueError('Unexpected pre-existing private PipeWire socket.')
    config_dir = runtime / 'isle-pipewire-config'
    config_dir.mkdir(mode=0o700)
    # Use a unique config basename so normal pipewire.conf.d fragments are not loaded.
    config = config_dir / 'isle-devkit.conf'
    shutil.copyfile(PIPEWIRE_CONFIG, config)
    env = dict(os.environ, PIPEWIRE_RUNTIME_DIR=str(runtime),
               PIPEWIRE_REMOTE=PIPEWIRE_SOCKET,
               PIPEWIRE_CONFIG_DIR=str(config_dir), PIPEWIRE_CONFIG_NAME=config.name)
    proc = subprocess.Popen(['pipewire', '-c', str(config)],
                            env=env, stdin=subprocess.DEVNULL,
                            stdout=output, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + timeout
        while True:
            if proc.poll() is not None:
                raise ValueError(f'Private PipeWire exited ({proc.returncode}) before readiness.')
            if socket_at(path):
                output.write(b'Private PipeWire socket ready; host media socket not mounted.\n')
                return proc
            if time.monotonic() >= deadline:
                raise ValueError('Private PipeWire socket did not become ready.')
            time.sleep(0.1)
    except BaseException:
        stop(proc)
        raise


def start_private_policy(runtime, output):
    """Link the private video streams without discovering physical devices."""
    if not socket_at(runtime / PIPEWIRE_SOCKET):
        raise ValueError('Private PipeWire socket missing; refusing to start policy manager.')
    if not (WIREPLUMBER_DATA / 'wireplumber.conf').is_file():
        raise ValueError('Missing distribution WirePlumber 0.5 configuration.')
    state = runtime / 'isle-wireplumber'
    state.mkdir(mode=0o700)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PIPEWIRE_', 'WIREPLUMBER_'))}
    env.update(PIPEWIRE_RUNTIME_DIR=str(runtime), PIPEWIRE_REMOTE=PIPEWIRE_SOCKET,
               WIREPLUMBER_CONFIG_DIR=str(WIREPLUMBER_DATA),
               WIREPLUMBER_DATA_DIR=str(WIREPLUMBER_DATA),
               XDG_CONFIG_HOME=str(state / 'config'), XDG_STATE_HOME=str(state / 'state'),
               XDG_CACHE_HOME=str(state / 'cache'), XDG_DATA_HOME=str(state / 'data'))
    # The policy profile supplies linking/permissions but no physical device monitors.
    proc = subprocess.Popen(['wireplumber', '--profile=policy'], env=env,
                            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
    try:
        time.sleep(0.5)
        if proc.poll() is not None:
            raise ValueError(f'Private WirePlumber policy exited ({proc.returncode}) during startup.')
        output.write(b'Private WirePlumber policy running (no hardware monitors); stream linking not yet confirmed.\n')
        return proc
    except BaseException:
        stop(proc)
        raise


def supervise(log, *, timeout=35):
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    if os.environ.get('ISLE_DEVKIT_PRIVATE') != '1' or not os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        raise ValueError('Missing private Devkit session environment.')
    if (runtime / 'bus').exists() or (runtime / 'systemd/private').exists():
        raise ValueError('Host activation sockets are still visible; refusing to launch.')
    if not socket_at(runtime / HOST_DISPLAY) or socket_at(runtime / NESTED_DISPLAY):
        raise ValueError('Unexpected private Wayland socket layout.')
    probe_host_display(runtime)
    shell = pipewire = policy = None
    with open(log, 'ab', buffering=0) as output:
        try:
            configure_extensions(output)
            pipewire = start_private_pipewire(runtime, output)
            policy = start_private_policy(runtime, output)
            # Seed only the private activation environment BEFORE Shell starts.
            # The directly spawned Shell/viewer still inherit the host display.
            env = dict(os.environ, WAYLAND_DISPLAY=NESTED_DISPLAY,
                       PIPEWIRE_RUNTIME_DIR=str(runtime), PIPEWIRE_REMOTE=PIPEWIRE_SOCKET)
            subprocess.run(['dbus-update-activation-environment', 'WAYLAND_DISPLAY', 'PIPEWIRE_RUNTIME_DIR', 'PIPEWIRE_REMOTE'],
                           env=env, stdout=output, stderr=subprocess.STDOUT, check=True, timeout=5)
            output.write(b'Host Wayland connection probe passed; starting nested Shell.\n')
            started = time.monotonic()
            shell = subprocess.Popen(['gnome-shell', '--devkit', '--wayland',
                                      '--wayland-display='+NESTED_DISPLAY],
                                     stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + timeout
            while not socket_at(runtime / NESTED_DISPLAY):
                if policy is not None and policy.poll() is not None:
                    raise ValueError(f'Private WirePlumber policy exited ({policy.returncode}); see {log}.')
                if shell.poll() is not None:
                    raise ValueError(f'Nested Shell exited ({shell.returncode}) before creating its display; see {log}.')
                if time.monotonic() >= deadline:
                    raise ValueError(f'Nested Shell display did not become ready; see {log}.')
                time.sleep(0.1)
            print('Nested display socket created; waiting for Devkit window. Close it or press Ctrl+C to stop.', flush=True)
            output.write(b'Nested display socket created (viewer not yet confirmed).\n')
            code = shell.wait()
            elapsed = time.monotonic() - started
            output.write(f'Nested Shell exit status: {code} after {elapsed:.1f}s\n'.encode())
            if code == 0 and elapsed < 8:
                raise ValueError(f'Nested Shell exited after {elapsed:.1f}s before a usable window was confirmed; see {log}.')
            if code:
                raise ValueError(f'Nested Shell exited ({code}); see {log}.')
        finally:
            try:
                stop(shell)
            finally:
                try:
                    stop(policy)
                finally:
                    stop(pipewire)
    # Exiting the private PID namespace tears down any remaining activated services.


def run_session(project, bwrap, runtime, socket, log, weather_scenario=None):
    spawning = interrupted = False

    def interrupt(*_):
        nonlocal interrupted
        if spawning:
            # Keep the process handle if a signal arrives inside Popen.
            interrupted = True
            return
        raise KeyboardInterrupt

    # Cover staging as well as the running session.
    handlers = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        with log.open('a', buffering=1) as output:
            try:
                with tempfile.TemporaryDirectory(prefix='isle-devkit-runtime-', dir='/tmp') as temp:
                    private = Path(temp)
                    env = prepare_session(project, private, os.environ, output, weather_scenario)
                    cmd = sandbox_command(bwrap, runtime, socket, private, Path(__file__).resolve(), log)
                    proc = None
                    try:
                        spawning = True
                        try:
                            proc = subprocess.Popen(cmd, env=env, stdout=output, stderr=subprocess.STDOUT)
                        finally:
                            spawning = False
                        if interrupted:
                            raise KeyboardInterrupt
                        print('Live output: tail -f', log, flush=True)
                        code = proc.wait()
                        if code:
                            raise ValueError(f'Isolated Devkit failed ({code}); see {log}.')
                    finally:
                        stop(proc)
            except KeyboardInterrupt:
                print('Stopping private Devkit session.', file=output)
                print('\nStopping private Devkit session.', flush=True)
            except Exception as error:
                print(f'ERROR: {error}', file=output)
                raise
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    print('Devkit ended. Log:', log, flush=True)


def launch(project, weather_scenario=None):
    if os.environ.get('ISLE_DEVKIT_PRIVATE') or os.environ.get('DCONF_PROFILE') not in (None, '', 'user'):
        raise ValueError('Launch from the regular host session, not another Devkit or custom dconf profile.')
    if os.getuid() == 0:
        raise ValueError('Do not run Devkit as root.')
    bwrap = shutil.which('bwrap')
    if not bwrap:
        raise ValueError('Bubblewrap (bwrap) is required for safe Devkit isolation. Install your distribution’s bubblewrap package.')
    for command in ('dbus-run-session', 'dbus-update-activation-environment', 'glib-compile-schemas',
                    'gnome-shell', 'gsettings', 'pipewire', 'wireplumber'):
        if not shutil.which(command):
            raise ValueError('Missing Devkit dependency: '+command)
    if not PIPEWIRE_CONFIG.is_file():
        raise ValueError('Missing distribution PipeWire configuration: '+str(PIPEWIRE_CONFIG))
    if not (WIREPLUMBER_DATA / 'wireplumber.conf').is_file():
        raise ValueError('Missing distribution WirePlumber 0.5 configuration.')
    runtime, socket = host_runtime(os.environ, os.getuid())
    if not (Path('/usr/libexec/mutter-devkit').is_file() or shutil.which('mutter-devkit')):
        raise ValueError('Mutter Devkit viewer not found; check rpm -q mutter-devel mutter-devkit. No packages installed automatically.')
    # One lock per user session, held until the sandbox wrapper has exited.
    lock_fd = os.open(runtime / 'isle-devkit.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('An Isle Devkit session is already running.') from None
        logs = Path.home() / '.local/state/isle-devkit/logs'
        logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, filename = tempfile.mkstemp(prefix=time.strftime('%Y%m%d-%H%M%S-'), suffix='.log', dir=logs)
        os.close(fd)
        log = Path(filename)
        print('Devkit log:', log, flush=True)
        print('Host session remains outside the private runtime and PID namespaces.', flush=True)
        run_session(project, bwrap, runtime, socket, log, weather_scenario)


def main(argv, project=PROJECT):
    if len(argv) == 2 and argv[0] == '--inside':
        supervise(Path(argv[1]))
        return

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--weather-scenario', metavar='SCENARIO',
                        help='Use a private Weather fixture. Pass list to show available scenarios.')
    scenario = parser.parse_args(argv).weather_scenario
    if scenario is not None:
        names = sorted(path.stem for path in (project / WEATHER_FIXTURES).glob('*.json')
                       if path.is_file())
        if scenario == 'list':
            print('\n'.join(names))
            return
        if scenario not in names:
            parser.error(f'Unknown Weather scenario {scenario!r}. Use --weather-scenario list.')
    launch(project, scenario)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit('ERROR: '+str(error))
