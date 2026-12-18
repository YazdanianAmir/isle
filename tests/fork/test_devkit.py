# SPDX-License-Identifier: GPL-3.0-or-later
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('devkit_session', PROJECT/'scripts/devkit.py')
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)

class DevkitTests(unittest.TestCase):
    def test_weather_scenario_arguments(self):
        with patch.object(d, 'launch') as launch:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                d.main(['--weather-scenario', 'list'])
            names = stdout.getvalue().splitlines()
            self.assertEqual(names, sorted(names))
            self.assertIn('clear-day', names)
            self.assertIn('provider-failure', names)

            stderr = io.StringIO()
            with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                d.main(['--weather-scenario', '../clear-day'])
            self.assertEqual(error.exception.code, 2)
            self.assertIn('Unknown Weather scenario', stderr.getvalue())
            launch.assert_not_called()

            d.main(['--weather-scenario', 'clear-day'])
            launch.assert_called_once_with(PROJECT, 'clear-day')
            launch.reset_mock()
            d.main([])
            launch.assert_called_once_with(PROJECT, None)

    def test_environment(self):
        env = {key:'host-value' for key in d.REMOVE}
        env.update(HOME='/home/test', XDG_RUNTIME_DIR='/run/user/1000', WAYLAND_DISPLAY='wayland-0')
        snapshot = env.copy()
        child = d.child_env(env, Path('/project/devkit-dconf-profile'))
        self.assertEqual(env, snapshot)
        self.assertFalse((set(d.REMOVE)-{'PIPEWIRE_REMOTE'}) & set(child))
        self.assertEqual(child['WAYLAND_DISPLAY'], d.HOST_DISPLAY)
        self.assertEqual(child['PIPEWIRE_REMOTE'], d.PIPEWIRE_SOCKET)
        self.assertEqual(child['PIPEWIRE_RUNTIME_DIR'], env['XDG_RUNTIME_DIR'])
        self.assertEqual(child['GIO_USE_VFS'], 'local')
        self.assertEqual(child['GVFS_DISABLE_FUSE'], '1')
        self.assertEqual(child['GTK_A11Y'], 'none')
        self.assertEqual(child['ADW_DISABLE_PORTAL'], '1')
        self.assertEqual(child['GTK_USE_PORTAL'], '0')
        self.assertEqual(child['TMPDIR'], '/tmp')
        self.assertEqual(child['DCONF_PROFILE'], '/project/devkit-dconf-profile')

    def test_command(self):
        runtime=Path('/run/user/1000'); sock=runtime/'wayland-0'; private=Path('/tmp/private')
        cmd=d.sandbox_command('/usr/bin/bwrap',runtime,sock,private,Path('/fork/scripts/devkit.py'),Path('/log'))
        self.assertIn('--unshare-pid',cmd); self.assertIn('--die-with-parent',cmd)
        self.assertIn('--new-session',cmd)
        i=cmd.index('--tmpfs')
        self.assertEqual(cmd[i-2:i+8],
                         ['--perms','01777','--tmpfs','/tmp',
                          '--bind',str(private),str(private),
                          '--bind',str(private),str(runtime)])
        i=cmd.index(str(sock)); self.assertEqual(cmd[i-1:i+2],['--ro-bind',str(sock),str(runtime/d.HOST_DISPLAY)])
        self.assertIn('dbus-run-session',cmd); self.assertNotIn('--unsafe-mode',cmd)

    def test_temporary_entry_point_and_log_are_reexposed(self):
        runtime = Path('/run/user/1000')
        script = Path('/tmp/checkout/scripts/devkit.py')
        log = Path('/tmp/state/devkit.log')
        cmd = d.sandbox_command('bwrap',runtime,runtime/'wayland-0',Path('/tmp/private'),script,log)
        i = cmd.index('--')
        self.assertEqual(cmd[i-6:i],['--ro-bind',str(script),str(script),'--bind',str(log),str(log)])

    def test_portal_activation_filtered(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); services=root/'data/dbus-1/services'; services.mkdir(parents=True)
            private=root/'private'; private.mkdir()
            for filename,name in [('org.freedesktop.portal.Documents','org.freedesktop.portal.Documents'),
                                  ('renamed','org.freedesktop.impl.portal.PermissionStore'),
                                  ('org.freedesktop.portal.Desktop','org.freedesktop.portal.Desktop'),
                                  ('org.freedesktop.systemd1','org.freedesktop.systemd1'),
                                  ('org.gtk.vfs.Daemon','org.gtk.vfs.Daemon'),
                                  ('org.freedesktop.Flatpak','org.freedesktop.Flatpak'),
                                  ('org.gnome.Shell.Extensions.GSConnect','org.gnome.Shell.Extensions.GSConnect'),
                                  (d.ISLE_DAEMON, d.ISLE_DAEMON),
                                  ('org.example.Safe','org.example.Safe')]:
                (services/(filename+'.service')).write_text('[D-BUS Service]\nName='+name+'\nExec=/usr/bin/false\n')
            config=d.private_bus_config(private,{'XDG_DATA_HOME':str(root/'data')})
            self.assertIn('org.example.Safe.service',[p.name for p in private.rglob('*.service')])
            self.assertFalse(any(d.portal_service(p.stem) or p.stem=='renamed' for p in private.rglob('*.service')))
            self.assertNotIn('standard_session_servicedirs',config.read_text())
            cmd=d.sandbox_command('bwrap',Path('/run/user/1000'),Path('/run/user/1000/wayland-0'),private,Path('/fork/scripts/devkit.py'),Path('/log'))
            self.assertIn('--config-file='+str(config),cmd)
            if not all(shutil.which(c) for c in ('dbus-run-session','dbus-send')):
                self.skipTest('D-Bus command line tools unavailable')
            output=subprocess.check_output(['dbus-run-session','--config-file='+str(config),'--','dbus-send','--session','--print-reply','--dest=org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus.ListActivatableNames'],text=True,timeout=10)
            self.assertIn('org.example.Safe',output)
            self.assertIn(d.ISLE_DAEMON, output)
            self.assertNotIn('org.freedesktop.portal.',output)
            self.assertNotIn('org.freedesktop.impl.portal.',output)
            self.assertNotIn('org.freedesktop.systemd1',output)
            self.assertNotIn('org.gtk.vfs.',output)
            self.assertNotIn('org.freedesktop.Flatpak',output)
            self.assertNotIn('org.gnome.Shell.Extensions.GSConnect',output)
            result=subprocess.run(['dbus-run-session','--config-file='+str(config),'--','dbus-send','--session','--print-reply','--dest=org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus.StartServiceByName','string:org.freedesktop.portal.Documents','uint32:0'],capture_output=True,text=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('ServiceUnknown',result.stderr)

    def test_no_host_bus(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {'XDG_RUNTIME_DIR':t,'ISLE_DEVKIT_PRIVATE':'1','DBUS_SESSION_BUS_ADDRESS':'private'}), patch.object(d.subprocess,'Popen') as popen:
            (Path(t)/'systemd').mkdir(); (Path(t)/'systemd/private').touch()
            with self.assertRaisesRegex(ValueError,'activation sockets'): d.supervise(Path(t)/'log')
            popen.assert_not_called()

    def test_no_unisolated_fallback(self):
        with patch.dict(os.environ,{},clear=True), patch.object(d.os,'getuid',return_value=1000), patch.object(d.shutil,'which',return_value=None), patch.object(d.subprocess,'Popen') as popen:
            with self.assertRaisesRegex(ValueError,'Bubblewrap'): d.launch(PROJECT)
            popen.assert_not_called()

    def test_extension_selection(self):
        for raw, expected in [("@as []", [d.ISLE]),
                              (repr(['glyphous@example', d.BMS, 'gsconnect@example']), [d.ISLE,d.BMS])]:
            with tempfile.TemporaryDirectory() as t:
                profile=Path(t)/'profile'; profile.write_text(d.PROFILE)
                with patch.dict(os.environ,{'DCONF_PROFILE':str(profile)}), patch.object(d.subprocess,'check_output',return_value=raw), patch.object(d.subprocess,'run') as run, open(Path(t)/'log','wb') as out:
                    d.configure_extensions(out)
                    self.assertEqual(run.call_args_list[0].args[0],['gsettings','set','org.gnome.shell','enabled-extensions',repr(expected)])
                    self.assertEqual(run.call_count,3)

    def test_supervisor_waits_only_for_shell(self):
        for code, elapsed in ((0, 12), (1, 12), (0, 1)):
            with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {'XDG_RUNTIME_DIR':t,'ISLE_DEVKIT_PRIVATE':'1','DBUS_SESSION_BUS_ADDRESS':'private'}), socket.socket(socket.AF_UNIX) as host, socket.socket(socket.AF_UNIX) as nested:
                host.bind(str(Path(t)/d.HOST_DISPLAY)); host.listen()
                shell=Mock(); shell.poll.return_value=code; shell.wait.return_value=code
                def spawn(args,**kw):
                    self.assertEqual(args[0],'gnome-shell'); self.assertNotIn('--unsafe-mode',args)
                    nested.bind(str(Path(t)/d.NESTED_DISPLAY)); return shell
                with patch.object(d,'configure_extensions'), patch.object(d,'start_private_pipewire',return_value=None), patch.object(d,'start_private_policy',return_value=None), patch.object(d.subprocess,'Popen',side_effect=spawn) as popen, patch.object(d.subprocess,'run') as run, patch.object(d.time,'monotonic',side_effect=[0,0,elapsed]):
                    if code or elapsed < 8:
                        with self.assertRaisesRegex(ValueError,'Nested Shell exited'): d.supervise(Path(t)/'log')
                    else: d.supervise(Path(t)/'log')
                    popen.assert_called_once(); shell.wait.assert_called_once(); shell.terminate.assert_not_called()
                    run.assert_called_once(); self.assertEqual(run.call_args.args[0],['dbus-update-activation-environment','WAYLAND_DISPLAY','PIPEWIRE_RUNTIME_DIR','PIPEWIRE_REMOTE'])
                    self.assertIn(f'Nested Shell exit status: {code}',(Path(t)/'log').read_text())

    def test_start_failure_cleans_up(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {'XDG_RUNTIME_DIR':t,'ISLE_DEVKIT_PRIVATE':'1','DBUS_SESSION_BUS_ADDRESS':'private'}), socket.socket(socket.AF_UNIX) as host:
            host.bind(str(Path(t)/d.HOST_DISPLAY)); host.listen(); shell=Mock(); shell.poll.return_value=None
            with patch.object(d,'configure_extensions'), patch.object(d,'start_private_pipewire',return_value=None), patch.object(d,'start_private_policy',return_value=None), patch.object(d.subprocess,'Popen',return_value=shell), patch.object(d.subprocess,'run'):
                with self.assertRaisesRegex(ValueError,'did not become ready'): d.supervise(Path(t)/'log',timeout=0)
            shell.terminate.assert_called_once()

    def test_host_socket_connection_failure(self):
        with tempfile.TemporaryDirectory() as t, socket.socket(socket.AF_UNIX) as host:
            host.bind(str(Path(t)/d.HOST_DISPLAY))
            with self.assertRaisesRegex(ValueError,'Cannot connect to host Wayland'):
                d.probe_host_display(Path(t))

    def test_extension_diagnostic_mode(self):
        with tempfile.TemporaryDirectory() as t:
            profile=Path(t)/'profile'; profile.write_text(d.PROFILE)
            for mode, expected in [('none',[]),('isle',[d.ISLE])]:
                with patch.dict(os.environ,{'DCONF_PROFILE':str(profile),'ISLE_DEVKIT_EXTENSIONS':mode}), patch.object(d.subprocess,'check_output',return_value=repr([d.BMS])), patch.object(d.subprocess,'run') as run, open(Path(t)/'log','wb') as out:
                    d.configure_extensions(out)
                    self.assertEqual(run.call_args_list[0].args[0][-1],repr(expected))
                    self.assertEqual(run.call_args_list[2].args[0][-1], 'true' if mode=='none' else 'false')

    def test_stuck_child_killed(self):
        proc=Mock(); proc.poll.return_value=None; proc.wait.side_effect=[subprocess.TimeoutExpired('child',3),0]
        d.stop(proc); proc.terminate.assert_called_once();proc.kill.assert_called_once()

    def test_pipewire_ready_and_no_host_config(self):
        with tempfile.TemporaryDirectory() as t, socket.socket(socket.AF_UNIX) as sock:
            runtime=Path(t); stock=runtime/'stock.conf'; stock.write_text('context.properties = { core.name = pipewire-0 }')
            proc=Mock(); proc.poll.return_value=None
            def spawn(args, **kw):
                self.assertEqual(args[0], 'pipewire')
                self.assertEqual(kw['env']['PIPEWIRE_RUNTIME_DIR'], t)
                self.assertEqual(kw['env']['PIPEWIRE_REMOTE'], d.PIPEWIRE_SOCKET)
                self.assertEqual(Path(args[-1]).read_text(), stock.read_text())
                sock.bind(str(runtime/d.PIPEWIRE_SOCKET)); return proc
            with patch.object(d,'PIPEWIRE_CONFIG',stock), patch.object(d.subprocess,'Popen',side_effect=spawn), open(runtime/'log','wb') as out:
                self.assertIs(d.start_private_pipewire(runtime,out),proc)
            self.assertIn('Private PipeWire socket ready', (runtime/'log').read_text())

    def test_pipewire_timeout_stops_only_private_process(self):
        with tempfile.TemporaryDirectory() as t:
            runtime=Path(t); stock=runtime/'stock.conf'; stock.write_text('test')
            proc=Mock(); proc.poll.return_value=None
            with patch.object(d,'PIPEWIRE_CONFIG',stock), patch.object(d.subprocess,'Popen',return_value=proc), open(runtime/'log','wb') as out:
                with self.assertRaisesRegex(ValueError,'PipeWire socket did not become ready'):
                    d.start_private_pipewire(runtime,out,timeout=0)
            proc.terminate.assert_called_once()

    def test_pipewire_stopped_on_shell_failure(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {'XDG_RUNTIME_DIR':t,'ISLE_DEVKIT_PRIVATE':'1','DBUS_SESSION_BUS_ADDRESS':'private'}), socket.socket(socket.AF_UNIX) as host:
            host.bind(str(Path(t)/d.HOST_DISPLAY)); host.listen()
            media=Mock(); media.poll.return_value=None
            with patch.object(d,'configure_extensions'), patch.object(d,'start_private_pipewire',return_value=media), patch.object(d,'start_private_policy',return_value=None), patch.object(d.subprocess,'run'), patch.object(d.subprocess,'Popen',side_effect=OSError('shell failed')):
                with self.assertRaisesRegex(OSError,'shell failed'): d.supervise(Path(t)/'log')
            media.terminate.assert_called_once()

    def test_policy_only_private_config_state_and_socket(self):
        with tempfile.TemporaryDirectory() as t, socket.socket(socket.AF_UNIX) as sock:
            runtime=Path(t); stock=runtime/'stock'; stock.mkdir(); (stock/'wireplumber.conf').write_text('test')
            sock.bind(str(runtime/d.PIPEWIRE_SOCKET)); proc=Mock(); proc.poll.return_value=None
            with patch.object(d,'WIREPLUMBER_DATA',stock), patch.object(d.subprocess,'Popen',return_value=proc) as popen, patch.object(d.time,'sleep'), patch.dict(os.environ,{'WIREPLUMBER_CONFIG_DIR':'host','PIPEWIRE_REMOTE':'host','XDG_STATE_HOME':'host'}), open(runtime/'log','wb') as out:
                self.assertIs(d.start_private_policy(runtime,out),proc)
                args=popen.call_args.args[0]; env=popen.call_args.kwargs['env']
                self.assertEqual(args,['wireplumber','--profile=policy'])
                self.assertEqual(env['PIPEWIRE_REMOTE'],d.PIPEWIRE_SOCKET)
                self.assertEqual(env['PIPEWIRE_RUNTIME_DIR'],t)
                self.assertEqual(env['WIREPLUMBER_CONFIG_DIR'],str(stock))
                self.assertEqual(env['XDG_STATE_HOME'],str(runtime/'isle-wireplumber/state'))

    def test_policy_refuses_missing_socket(self):
        with tempfile.TemporaryDirectory() as t, patch.object(d.subprocess,'Popen') as popen, open(Path(t)/'log','wb') as out:
            with self.assertRaisesRegex(ValueError,'PipeWire socket missing'): d.start_private_policy(Path(t),out)
            popen.assert_not_called()

    def test_policy_start_failure_stops_media(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {'XDG_RUNTIME_DIR':t,'ISLE_DEVKIT_PRIVATE':'1','DBUS_SESSION_BUS_ADDRESS':'private'}), socket.socket(socket.AF_UNIX) as host:
            host.bind(str(Path(t)/d.HOST_DISPLAY)); host.listen()
            media=Mock(); media.poll.return_value=None
            with patch.object(d,'configure_extensions'), patch.object(d,'start_private_pipewire',return_value=media), patch.object(d,'start_private_policy',side_effect=ValueError('policy failed')), patch.object(d.subprocess,'Popen') as popen:
                with self.assertRaisesRegex(ValueError,'policy failed'): d.supervise(Path(t)/'log')
            media.terminate.assert_called_once(); popen.assert_not_called()

    def test_policy_stopped_on_shell_failure(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, {'XDG_RUNTIME_DIR':t,'ISLE_DEVKIT_PRIVATE':'1','DBUS_SESSION_BUS_ADDRESS':'private'}), socket.socket(socket.AF_UNIX) as host:
            host.bind(str(Path(t)/d.HOST_DISPLAY)); host.listen()
            media=Mock(); media.poll.return_value=None; policy=Mock(); policy.poll.return_value=None
            with patch.object(d,'configure_extensions'), patch.object(d,'start_private_pipewire',return_value=media), patch.object(d,'start_private_policy',return_value=policy), patch.object(d.subprocess,'run'), patch.object(d.subprocess,'Popen',side_effect=OSError('shell failed')):
                with self.assertRaisesRegex(OSError,'shell failed'): d.supervise(Path(t)/'log')
            policy.terminate.assert_called_once(); media.terminate.assert_called_once()

class CheckoutStagingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = self.root / 'checkout'
        self.source = self.project / 'gnome-extension'
        schemas = self.source / 'schemas'
        schemas.mkdir(parents=True)
        (self.source / 'metadata.json').write_text(json.dumps({'uuid': d.ISLE}))
        self.source_entry = self.source / 'extension.js'
        self.source_entry.write_text('// checked-out source')
        self.schema = schemas / 'org.example.isle.test.gschema.xml'
        self.schema.write_text(
            '<schemalist><schema id="org.example.isle.test" path="/org/example/isle/test/">'
            '<key name="enabled" type="b"><default>false</default></key></schema></schemalist>'
        )
        self.cached_schema = schemas / 'gschemas.compiled'
        self.cached_schema.write_bytes(b'previous checkout cache')
        self.data = self.root / 'host-data'
        self.installed = self.data / 'gnome-shell/extensions' / d.ISLE
        self.installed.mkdir(parents=True)
        (self.installed / 'extension.js').write_text('// installed release')
        self.bms = self.installed.with_name(d.BMS)
        self.bms.mkdir()
        (self.bms / 'extension.js').write_text('// host BMS')
        self.host_database = self.root / 'host-config/dconf/user'
        self.host_database.parent.mkdir(parents=True)
        self.host_database.write_bytes(b'host settings')
        self.host_database.with_name('isle_devkit').write_bytes(b'old Devkit settings')
        services = self.data / 'dbus-1/services'
        services.mkdir(parents=True)
        self.service = services / f'{d.ISLE_DAEMON}.service'
        self.service.write_text(f'[D-BUS Service]\nName={d.ISLE_DAEMON}\nExec=/usr/bin/isled\n'
                                'SystemdService=isled.service\n')
        self.runtime = self.root / 'host-runtime'
        self.log = self.root / 'retained.log'
        self.host_env = {
            'HOME': str(self.root), 'PATH': os.environ.get('PATH', os.defpath),
            'XDG_RUNTIME_DIR': str(self.runtime),
            'XDG_DATA_HOME': str(self.data), 'XDG_CONFIG_HOME': str(self.host_database.parent.parent),
            'XDG_CACHE_HOME': str(self.root / 'host-cache'), 'XDG_STATE_HOME': str(self.root / 'host-state'),
            'XDG_DATA_DIRS': str(self.root / 'system-data'),
        }
        self.enterContext(patch.dict(os.environ, self.host_env, clear=True))
        self.gsettings = self.enterContext(patch.object(d.subprocess, 'check_output', return_value=repr([d.BMS])))
        self.staged_parent = None
        real_popen = subprocess.Popen
        self.wrapper = Mock(side_effect=self.spawn)
        # Compile fixture schemas with GLib. Only the outer session process is simulated.
        def popen(argv, *args, **kwargs):
            if argv[0] == 'glib-compile-schemas':
                self.staged_parent = Path(argv[-1]).parents[4]
                return real_popen(argv, *args, **kwargs)
            return self.wrapper(argv, *args, **kwargs)

        self.enterContext(patch.object(d.subprocess, 'Popen', side_effect=popen))

    def run_session(self, scenario=None):
        d.run_session(self.project, 'bwrap', self.runtime, self.runtime / 'wayland-0', self.log, scenario)

    def spawn(self, cmd, *, env, **kwargs):
        private = Path(env['XDG_DATA_HOME']).parent
        self.assertEqual(private, self.staged_parent)
        self.assertIn('--config-file='+str(private / 'session.conf'), cmd)
        staged = Path(env['XDG_DATA_HOME']) / 'gnome-shell/extensions' / d.ISLE
        self.assertEqual((staged / 'extension.js').read_bytes(), self.source_entry.read_bytes())
        self.assertNotEqual((staged / 'schemas/gschemas.compiled').read_bytes(), self.cached_schema.read_bytes())
        self.assertTrue((staged / 'schemas/gschemas.compiled').stat().st_size)
        (staged / 'extension.js').write_text('// disposable edit')
        self.assertEqual(env['ISLE_DEVKIT_HOST_BMS'], '1')
        self.assertEqual((staged.with_name(d.BMS) / 'extension.js').read_text(), '// host BMS')
        self.assertEqual(env['GSETTINGS_BACKEND'], 'dconf')
        self.assertEqual(Path(env['DCONF_PROFILE']).read_text(), d.PROFILE)
        for name in ('DATA', 'CONFIG', 'CACHE', 'STATE'):
            self.assertEqual(Path(env[f'XDG_{name}_HOME']), private / name.lower())
        staged_db = private / 'config/dconf/user'
        self.assertEqual(staged_db.read_bytes(), b'host settings')
        self.assertFalse(staged_db.with_name('isle_devkit').exists())
        staged_db.write_bytes(b'disposable settings')
        self.assertTrue(any(p.read_bytes() == self.service.read_bytes()
                            for p in private.glob(f'bus-services-*/{self.service.name}')))
        return Mock(wait=Mock(return_value=0), poll=Mock(return_value=0))

    def assert_host_unchanged(self):
        self.assertEqual((self.installed / 'extension.js').read_text(), '// installed release')
        self.assertEqual(self.host_database.read_bytes(), b'host settings')
        self.assertEqual(self.host_database.with_name('isle_devkit').read_bytes(), b'old Devkit settings')
        self.assertEqual(self.cached_schema.read_bytes(), b'previous checkout cache')

    def test_stages_working_tree_edits_and_compiles_fresh_schemas_on_every_launch(self):
        parents = set()
        for edit in ('// working tree edit', '// another working tree edit'):
            self.source_entry.write_text(edit)
            self.run_session()
            self.assertEqual(self.source_entry.read_text(), edit)
            self.assert_host_unchanged()
            self.assertFalse(self.staged_parent.exists())
            parents.add(self.staged_parent)
        self.assertEqual(self.wrapper.call_count, 2)
        self.assertEqual(len(parents), 2)
        self.assertIn(f'Devkit source: {self.source}', self.log.read_text())
        self.assertIn('Staged Isle source:', self.log.read_text())
        self.assertEqual(self.gsettings.call_args.kwargs['env']['XDG_DATA_HOME'], str(self.data))

    def test_weather_fixture_is_private_and_only_staged_on_request(self):
        scenario = 'clear-day'
        fixture = PROJECT / d.WEATHER_FIXTURES / f'{scenario}.json'
        source = self.project / d.WEATHER_FIXTURES / fixture.name
        source.parent.mkdir(parents=True)
        shutil.copyfile(fixture, source)

        def verify_fixture(*args, env, **kwargs):
            data = Path(env['XDG_DATA_HOME'])
            staged = data / 'isle-weather-fixture.json'
            self.assertEqual(set(data.rglob('*.json')), {staged, *(data / 'gnome-shell').rglob('*.json')})
            self.assertEqual(staged.read_bytes(), fixture.read_bytes())
            self.assertEqual(env[d.WEATHER_SCENARIO], scenario)
            return self.spawn(*args, env=env, **kwargs)

        def verify_live(*args, env, **kwargs):
            self.assertNotIn(d.WEATHER_SCENARIO, env)
            self.assertFalse((Path(env['XDG_DATA_HOME']) / 'isle-weather-fixture.json').exists())
            return self.spawn(*args, env=env, **kwargs)

        with patch.dict(os.environ, {d.WEATHER_SCENARIO: 'inherited'}):
            self.wrapper.side_effect = verify_fixture
            self.run_session(scenario)
            self.assertIn(f'Devkit Weather scenario: {scenario}', self.log.read_text())
            self.assertFalse(self.staged_parent.exists())
            self.wrapper.side_effect = verify_live
            self.run_session()
            self.assertEqual(os.environ[d.WEATHER_SCENARIO], 'inherited')
        self.assertFalse(self.staged_parent.exists())
        self.assert_host_unchanged()

    def test_missing_weather_fixture_aborts_before_wrapper_launch(self):
        with self.assertRaisesRegex(ValueError, 'Cannot stage Weather scenario clear-day'):
            self.run_session('clear-day')
        self.wrapper.assert_not_called()
        self.assertFalse(self.staged_parent.exists())
        self.assertIn('ERROR: Cannot stage Weather scenario clear-day', self.log.read_text())
        self.assert_host_unchanged()

    def test_schema_failure_removes_copy_and_retains_log(self):
        self.schema.write_text('<invalid')
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_session()
        self.wrapper.assert_not_called()
        self.assertFalse(self.staged_parent.exists())
        self.assertIn('ERROR:', self.log.read_text())
        self.assertIn('glib-compile-schemas', self.log.read_text())
        self.assert_host_unchanged()

    def test_startup_failure_removes_copy_and_retains_log(self):
        def fail(*args, **kwargs):
            self.spawn(*args, **kwargs)
            raise OSError('startup failed')

        self.wrapper.side_effect = fail
        with self.assertRaisesRegex(OSError, 'startup failed'):
            self.run_session()
        self.assertFalse(self.staged_parent.exists())
        self.assertIn('ERROR: startup failed', self.log.read_text())
        self.assert_host_unchanged()

    def test_interrupt_during_startup_stops_wrapper_and_removes_copy(self):
        proc = Mock(wait=Mock(return_value=0), poll=Mock(return_value=None))

        def spawn(*args, **kwargs):
            self.spawn(*args, **kwargs)
            signal.raise_signal(signal.SIGTERM)
            return proc

        self.wrapper.side_effect = spawn
        self.run_session()
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=3)
        self.assertFalse(self.staged_parent.exists())
        self.assertIn('Stopping private Devkit session.', self.log.read_text())
        self.assert_host_unchanged()


if __name__ == '__main__':
    unittest.main()
