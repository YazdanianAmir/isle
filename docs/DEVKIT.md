# GNOME Shell Devkit

Run from the fork root in a regular host Wayland terminal as your normal user:

```bash
python3 scripts/devkit.py
```

The launcher uses the current `gnome-extension/` directory, including uncommitted work. Every launch copies it to a new temporary data directory and compiles its GSettings schemas there. The live extension and checkout stay in place. The terminal prints the checkout and log paths. The log records the temporary extension path.

## Requirements and modes

Use GNOME Shell with the matching Mutter Devkit viewer, Bubblewrap, PipeWire, WirePlumber 0.5, D-Bus command-line tools, GLib schema tools and Python 3.11 or later. The launcher expects `/usr/share/pipewire/pipewire.conf` and `/usr/share/wireplumber/wireplumber.conf`. A compatible installed Isle daemon, such as the matching 1.8.6 daemon, provides the services used by Isle. Keep its ordinary user or system D-Bus activation registration available.

Default mode selects Isle and adds Blur My Shell (BMS) if enabled on the host. A user-installed BMS copy is staged alongside Isle. System BMS is discovered using the system data directories. To exercise delegation, use a BMS version with Popups opt-in support, enable Popups in the private session, and choose Glass or Clear Glass, Pill, and **Blur My Shell integration** in Isle’s Island → Look settings. Isle-only mode exercises the native fallback with the same Isle settings. For diagnostics, close the current viewer before running the next command:

```bash
ISLE_DEVKIT_EXTENSIONS=isle python3 scripts/devkit.py
ISLE_DEVKIT_EXTENSIONS=none python3 scripts/devkit.py
```

The fork’s previous extension-only host installer is outside the private verification workflow. The upstream [installation documentation](install.md) describes the source and package installation paths.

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
| Solar twilight | `solar-dawn`, `solar-dusk` |
| Sky and visibility | `clear-day`, `clear-night`, `partly-cloudy`, `overcast`, `fog` |
| Precipitation | `drizzle`, `rain`, `heavy-rain`, `freezing-rain`, `snow`, `heavy-snow`, `thunderstorm` |
| Temperature plots | `extreme-hot`, `extreme-cold`, `constant-temperature`, `narrow-range`, `wide-range` |
| Forecast boundaries and gaps | `midnight-crossing`, `missing-hourly-data`, `missing-pollen` |
| Provider states | `loading`, `provider-failure` |

The simulator defaults to a fixed Bucharest location. Configured World Clock cities with coordinates can use the same scenario. Weather uses the forecast fixture’s January 2025 date and local hour for current conditions, rolling hours, daily groups and astronomy. In `midnight-crossing`, the clock stays at 22:00 city-local time. The Overview graph extends into tomorrow, and selecting tomorrow shows its full available hourly forecast in both views. The automated regression advances the fixture clock to check rollover.

`missing-hourly-data` omits selected hourly samples to exercise gaps in the plot. Its first two dates show unavailable daily precipitation (`—`) and dates three through six show `0 mm`. `clear-day` shows `0 mm` for the first six dates. The seventh date is unavailable across fixtures because the hourly data ends before the closing midnight sample. `missing-pollen` keeps EU AQI and reports a missing pollen forecast in Bucharest. In `heavy-rain`, Today has positive pollen forecasts and the history section is empty because the fixture’s air data begins at today’s midnight. `loading` and `provider-failure` stay in their respective states for the session.

The twilight scenarios start at 07:00 and 18:00 Bucharest time, respectively, during nautical twilight. Compare them with `clear-day` and `clear-night`. The active stroke should blend into the marker's current color and the inactive portion should stay muted. Select a future day to check that both the marker and status disappear. For a winter polar-night comparison, select **Longyearbyen** if it is available among the configured World Clock cities.

Devkit validates the scenario name before launch and copies its JSON into the temporary data directory of the isolated session. See the [Weather reference](WEATHER.md#devkit-simulation-and-verification) for fixture structure and clock handling.

Isle Weather serves both views from the fixture without creating a network session, updating the live forecast cache or scheduling refreshes. The retained Devkit log names the selected scenario and reports any staging, loading or normalization error. A defective fixture leaves Weather unavailable for that simulation.

## Session isolation

A per-user-session lock allows one launch at a time. The disposable dconf profile starts from a snapshot of host preferences and keeps its writes in private config. Data, cache, state and runtime directories are temporary. Bubblewrap uses a separate PID namespace and masks the host runtime, exposing the host Wayland socket for the viewer. Each session also mounts a private `/tmp` so Xwayland can create its own display locks and sockets. The launcher binds the staged files back at their existing paths. PipeWire uses its own socket and WirePlumber runs its policy-only profile for stream linking.

The private bus discovers D-Bus service descriptors in the original host data paths before the child switches XDG directories. The compatible installed `isled` executable and ShelfWindow helper can start through their direct activation entries on that bus. The launcher reports a missing direct daemon entry. Portal, systemd, GVFS, Flatpak and GSConnect activation stays filtered. Devkit shares home files, devices, network and system D-Bus with the host. Use the regular host session for portal and hardware tests.

## Shutdown and logs

Close the window normally or press Ctrl+C. The launcher stops its wrapper and disposes of the staged source and private directories on close, interruption or startup failure. Logs are retained under `~/.local/state/isle-devkit/logs/`. Use the path printed at launch when checking rendering and shutdown.

```bash
grep -E 'Devkit source|Staged Isle source|Devkit Weather scenario|Isle daemon|Devkit extension selection|Nested Shell exit status|PipeWire|WirePlumber|ERROR:' "/path/from/launcher.log"
```
