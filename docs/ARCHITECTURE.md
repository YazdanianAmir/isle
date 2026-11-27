# Fork architecture

`custom-js` contains the Isle 1.7.3 extension customizations. `main` follows upstream. The GNOME Shell code and schema are in `gnome-extension/`. The existing Rust daemon supplies Isle’s D-Bus interfaces.

| Source | Responsibility |
|---|---|
| `src/pages/calendar.js`, `src/expanded.js`, `stylesheet.css` | Native Calendar sizes, aligned month grid and point-size typography |
| `src/pages/weather.js` | Weather overview and dashboard, with shared selection, requests, cache and graph actors |
| `src/weatherWidgets.js`, `src/weatherGraph.js` | Shared forecast and placeholder components, Cairo plot and naturally measured marker labels |
| `src/weatherAstronomy.js`, `src/cityWeather.js` | Offline Sun and Moon events and city-local day bounds |
| `src/island.js`, `src/controller.js` | BMS target and acknowledgment, native fallback, settings and Shell lifecycle |
| `src/voice.js`, `src/clipboard.js`, `src/thumbnails.js`, `src/widgets.js` | Cancelled operations, stream cleanup, atomic thumbnail writes and cover caching |

For Glass + Pill, Isle delegates blur once BMS acknowledges the target with `bms-popup-blurred`. Missing acknowledgment, Notch, and a disabled integration retain the native rendering path. The Weather city picker has a separate target and an opaque fallback. Both use BMS’s normal Popups pipeline and preferences.

Weather enters at the shared regular page height of 254 logical pixels in Standard or 304 in Large. The atmospheric tint is painted on the page surface. Overview and Dashboard share one selected city-local date. Day buttons and presentation changes render from the existing cache. Collapse falls back to Today when the selected date is outside Overview's five-day range. City changes and tab entry reset the date. The Dashboard graph metric remains independent. Source and refresh handling own forecast requests. Dashboard keeps its own dimensions and uses the island’s existing width and height transitions.

The expanded Weather Dashboard sizes its forecast sidebar to the shared content height. The forecast buttons share any spare height evenly, with the row contents vertically centered.

The [Devkit Weather simulator](DEVKIT.md#weather-simulation) branches at the cache's request entry point. It stores normalized fixture results separately from live entries and supplies a fixed, city-local clock to the shared forecast views. The branch stays active if the fixture fails, so Weather retains the unavailable presentation throughout that simulation.

Weather stops the shared sky before reparenting it and starts playback once the icon is mapped, forecast data is visible, and both animation settings permit it. Graph positions use elapsed time. Overview's Today graph can span city-local midnight. Future Overview selections show forecast conditions and the full selected day, using the same city-local bounds as Dashboard. Both preserve the provider's daily extrema separately from hourly samples.

The [regression runner](TESTING.md) reads this working copy. [Devkit](DEVKIT.md) gives each launch its own source copy, schema, settings and session services. The configuration kit retains the original templates, transaction history and rollback tests.
