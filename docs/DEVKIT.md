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

## Weather simulation

Open Weather in the private Devkit viewer after choosing a scenario. List scenarios without starting a session. A launch with no scenario uses live Weather.

```bash
python3 scripts/devkit.py --weather-scenario list
python3 scripts/devkit.py --weather-scenario clear-night
python3 scripts/devkit.py --weather-scenario midnight-crossing
python3 scripts/devkit.py --weather-scenario provider-failure
python3 scripts/devkit.py
```

| What to exercise | Scenario names |
| --- | --- |
| Sky and visibility | `clear-day`, `clear-night`, `partly-cloudy`, `overcast`, `fog` |
| Precipitation | `drizzle`, `rain`, `heavy-rain`, `freezing-rain`, `snow`, `heavy-snow`, `thunderstorm` |
| Temperature plots | `extreme-hot`, `extreme-cold`, `constant-temperature`, `narrow-range`, `wide-range` |
| Forecast boundaries and gaps | `midnight-crossing`, `missing-hourly-data`, `missing-pollen` |
| Provider states | `loading`, `provider-failure` |

The simulator starts at a fixed Bucharest location. Any configured World Clock city can also use the selected scenario. Weather uses the fixture’s January 2025 date and local hour for the current reading, rolling forecast, daily groups and astronomy. `midnight-crossing` starts at 22:00 local time. Today in Overview rolls into tomorrow. Selecting tomorrow shows its full day in both presentations. `missing-pollen` keeps EU AQI and reports a missing pollen forecast at the default location. `loading` stays in the existing loading presentation, and `provider-failure` stays in the unavailable presentation for the session.

Devkit validates the scenario name before launch and copies its JSON into the temporary data directory of the isolated session. The source [fixtures](../tests/fork/fixtures/weather/) live under the test suite, outside the release package inputs. Each JSON has a scenario name and an outcome. Forecast outcomes include a fixed `now` and Open-Meteo-shaped `weather` and `air` responses. Their Unix timestamps encode local wall times on a UTC reference calendar. The page shifts those times and its clock together into the selected city's zone before normalization.

Isle Weather serves both views from the fixture without creating a network session, updating the live forecast cache or scheduling refreshes. The retained Devkit log names the selected scenario and reports any staging, loading or normalization error. A defective fixture leaves Weather unavailable for that simulation.

## Session isolation

A per-user-session lock allows one launch at a time. The disposable dconf profile starts from a snapshot of host preferences and keeps its writes in private config. Data, cache, state and runtime directories are temporary. Bubblewrap uses a separate PID namespace and masks the host runtime, exposing the host Wayland socket for the viewer. PipeWire uses its own socket and WirePlumber runs its policy-only profile for stream linking.

The private bus discovers D-Bus service descriptors in the original host data paths before the child switches XDG directories. The compatible installed `isled` executable and ShelfWindow helper can start through their direct activation entries on that bus. The launcher reports a missing direct daemon entry. Portal, systemd, GVFS, Flatpak and GSConnect activation stays filtered. Devkit shares home files, devices, network and system D-Bus with the host. Use the regular host session for portal and hardware tests, and keep the About page’s installation/update action out of development sessions.

## Shutdown and logs

Close the window normally or press Ctrl+C. The launcher stops its wrapper and disposes of the staged source and private directories on close, interruption or startup failure. Logs are retained under `~/.local/state/isle-devkit/logs/`. Use the path printed at launch when checking rendering and shutdown.

```bash
grep -E 'Devkit source|Staged Isle source|Isle daemon|Devkit extension selection|Nested Shell exit status|PipeWire|WirePlumber|ERROR:' "/path/from/launcher.log"
```
