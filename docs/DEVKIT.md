# GNOME Shell Devkit

Run from the fork root in a regular host Wayland terminal as your normal user:

```bash
python3 scripts/devkit.py
```

The launcher uses the current `gnome-extension/` directory, including uncommitted work. Every launch copies it to a new temporary data directory and compiles its GSettings schemas there. The live extension and checkout stay in place. The terminal prints the checkout and log paths. The log records the temporary extension path.

## Requirements and modes

Use GNOME Shell with the matching Mutter Devkit viewer, Bubblewrap, PipeWire, WirePlumber 0.5, D-Bus command-line tools, GLib schema tools and Python 3.11 or later. The launcher expects `/usr/share/pipewire/pipewire.conf` and `/usr/share/wireplumber/wireplumber.conf`. A compatible installed Isle daemon, such as the matching 1.7.3 daemon, provides the services used by Isle. Keep its ordinary user or system D-Bus activation registration available.

Default mode selects Isle and adds BMS if enabled in the host. A user-installed BMS copy is staged alongside Isle. System BMS is discovered using the system data directories. For diagnostics, close the current viewer before running the next command:

```bash
ISLE_DEVKIT_EXTENSIONS=isle python3 scripts/devkit.py
ISLE_DEVKIT_EXTENSIONS=none python3 scripts/devkit.py
```

## Session isolation

A per-user-session lock allows one launch at a time. The disposable dconf profile starts from a snapshot of host preferences and keeps its writes in private config. Data, cache, state and runtime directories are temporary. Bubblewrap uses a separate PID namespace and masks the host runtime, exposing the host Wayland socket for the viewer. PipeWire uses its own socket and WirePlumber runs its policy-only profile for stream linking.

The private bus discovers D-Bus service descriptors in the original host data paths before the child switches XDG directories. The compatible installed `isled` executable and ShelfWindow helper can start through their direct activation entries on that bus. The launcher reports a missing direct daemon entry. Portal, systemd, GVFS, Flatpak and GSConnect activation stays filtered. Devkit shares home files, devices, network and system D-Bus with the host. Use the regular host session for portal and hardware tests, and keep the About page’s installation/update action out of development sessions.

## Shutdown and logs

Close the window normally or press Ctrl+C. The launcher stops its wrapper and disposes of the staged source and private directories on close, interruption or startup failure. Logs are retained under `~/.local/state/isle-devkit/logs/`. Use the path printed at launch when checking rendering and shutdown.

```bash
grep -E 'Devkit source|Staged Isle source|Isle daemon|Devkit extension selection|Nested Shell exit status|PipeWire|WirePlumber|ERROR:' "/path/from/launcher.log"
```
