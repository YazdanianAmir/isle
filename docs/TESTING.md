# Regression and desktop checks

From the fork root, run:

```bash
bash scripts/test-isle-regressions.sh
```

The runner requires Node 22 or later, Python 3.11 or later, GJS, `glib-compile-schemas`, `dbus-run-session` and `dbus-send`. It runs the upstream Node and GJS extension tests, validates the source schema, and runs the fork’s Node, GJS and Python regressions. Upstream Rust checks remain in CI.

- Weather covers provider and offline Sun/Moon events, day bounds across DST, full selected-day hourly graphs (including late today), rolling hours across midnight, preservation of daily extrema, marker alignment for unequal time intervals, both plot sizes, compact pollen states, astronomy card order, sky remapping, loading, cache and request lifecycle.
- Weather simulation covers every fixture in both presentations, midnight rollover, missing data, provider states, city switching, and zero native Weather client or Soup activity. It also covers missing, malformed, and unnormalizable fixtures.
- Calendar covers both native heights, four- to six-week grids, text sizing and fractional pixel alignment.
- BMS covers Pill ownership, native fallback, and picker activation and closure.
- Lifecycle, shutdown and media cover deferred work, stale callbacks, cache invalidation, stream closing and atomic thumbnail publication.
- Devkit covers working-copy staging, fresh schema compilation, settings isolation, service discovery and cleanup. It also covers scenario listing and validation, private fixture staging and cleanup, and failure before launch if staging fails. The Python tests use temporary fixtures, mocked compositor and media processes, and a disposable D-Bus session.

Historical migration and rollback tests remain in the configuration kit. The offline tests and schema check can run outside GNOME Shell.

## Desktop acceptance

Start `python3 scripts/devkit.py` from a normal Wayland terminal. Use the `isle` and `none` [diagnostic modes](DEVKIT.md#requirements-and-modes) one at a time if needed.

- **Regressions (pending)** — the runner should pass the upstream checks and the fork coverage above.
- **Weather simulation startup (pending)** — use [scenario commands](DEVKIT.md#weather-simulation) and check that the retained log names the scenario. Confirm listing and unknown names exit without opening a viewer. An ordinary launch should still load live Weather.
- **Weather simulation behavior (pending)** — use `midnight-crossing` and confirm that changing cities preserves the 22:00 local start, Overview crosses into tomorrow, and Dashboard stays within its selected day. Check that `missing-pollen` still shows EU AQI and that `loading` and `provider-failure` settle into their respective states.
- **Weather simulation rendering (pending)** — compare `clear-night`, `heavy-snow`, and `thunderstorm` in both views. Check that the condition art and graph labels remain legible, and compare the flat, narrow, and wide temperature plots without changing Weather preferences.
- **Weather simulation viewer-close shutdown (pending)** — close the viewer normally with a scenario active. Check the retained log for `Nested Shell exit status: 0` and verify the logged staged extension path and its session data directory are gone.
- **Weather polish (pending desktop check)** — in both presets, check that the tint fades at the top and bottom of Overview, the larger icons fit, and small changes such as 3°C to 5°C stay cool and use only a fraction of the graph height. In Dashboard, check that the date sits beside the city and Collapse dashboard stays on the right.
- **Weather Overview summary alignment (pending desktop check)** — in Standard and Large, confirm the summary and daily high/low align with the left edge below the icon and temperature. Compare the metric positions, graph proportions and spacing with the original layout. Check for clipping or scrollbars with short and long descriptions, and confirm the summary returns to its Dashboard position on expand.
- **Weather graph accuracy (pending desktop check)** — in Overview and Dashboard, compare unequal time gaps and confirm each visible temperature, icon, and time is centered on its plotted point. Near city-local midnight, Overview can include the next day's hours while Dashboard stays on its selected date. Compare any daily/hourly discrepancy with the original provider response.
- **Weather animation (pending desktop check)** — in both presets, rapidly expand and collapse on an animated condition. Confirm motion resumes without duplicate particles, stops on another tab or when the island closes, and respects both the Weather and GNOME animation settings. Close the viewer normally while Weather is active and check shutdown separately.
- **Weather overview (pending desktop check)** — enter Weather from other regular tabs in Standard and Large. Check the shared 254 and 304 logical pixel page heights, the existing widths, and smooth tab transitions. In Overview, check that the tint blends into the island with no inner border, the graph labels are readable, and all five forecast groups fit without scrolling at default text scale. Verify the city picker, BMS translucency, and the rolling graph across city-local midnight. Expand and collapse, then change tabs while expanded and return. Only Dashboard should request larger dimensions. Repeat rapid navigation with animations enabled and disabled, and repeat the fit check at elevated text scale.
- **Weather layout (pending)** — in Standard and Large at default scale, switch metrics, cities and dates. Check that Pollen, Sun and Moon stay in place, the lower columns line up at both edges, and Moon is fully visible without a scrollbar. Weather details should distribute spare height among its rows and leave the usual gap above Daily peaks. All four plots should use the same height, with two pixels moved from the gap above the markers into the drawing area. Check that the main card and marker positions stay the same. At elevated text scale, check for clipping and confirm genuine overflow remains scrollable.
- **GNOME rendering (pending)** — verify that the terminal identifies the fork checkout. Check Calendar weekday alignment, Weather Sun/Moon and EU AQI visibility in Standard and Large, and scrolling at elevated text scale. Switch all four graphs and confirm the current day and city selection. In Glass + Pill, check BMS with host BMS enabled, then check the fallback with Isle’s integration disabled. Confirm the private Isle daemon starts and that a preference changed in Devkit leaves the host preference intact.
- **Normal viewer-close shutdown (pending)** — close the viewer normally while Weather is active. Check the retained log for `Nested Shell exit status: 0` and verify the logged staged source path is gone. Check Ctrl+C on a separate launch.
