# Weather reference

This document specifies the current JavaScript Weather implementation on `custom-js`. Both presentations run in GNOME Shell and share the same location, forecast data and date selection. Backend extraction and a possible Rust migration are planned work.

## Overview and Dashboard

| | Overview | Dashboard |
| --- | --- | --- |
| Layout | The upstream regular tab size, 600 × 150 in Standard and 720 × 210 in Large before UI scaling. Conditions sit beside the flexible hourly graph. A feathered atmospheric tint can span the page. | The expanded view, 720 × 580 in Standard and 860 × 620 in Large before UI scaling. |
| Conditions | City picker, sky art, temperature, summary and daily high and low. Feels-like temperature, wind, humidity and available rain probability stack below the summary in the same narrow column. A future selection adds the **Forecast** label. | City-local date and conditions, plus Weather details, Daily peaks, Pollen, Sun and Moon cards. The status can show an update in progress or a cached forecast. |
| Forecast selection | The five-day strip is hidden. Overview can still show a date carried over from Dashboard. | Up to seven days including Today, shown as buttons with daily icons and range bars scaled against the available forecast’s low and high. |
| Hourly display | Temperature. Today shows valid samples in the next ten hours and may cross midnight. A future date shows the available hours of that city-local day. | The full selected city-local day for Temperature, Wind, Humidity or Rain chance, including earlier hours on Today. When the atmospheric temperature graph is disabled, Temperature uses a compact hourly strip. |

Hover or focus the umbrella row to see the city-local forecast hour in a tooltip. On Today it contains the current city-local time. A future date uses the hour ending at its representative sample. The range follows Isle’s 12/24-hour preference. The hourly probability covers the interval ending at the provider timestamp. [Open-Meteo Forecast API](https://open-meteo.com/en/docs)

The Dashboard body fills its scroll viewport. The hourly plot and the lower cards share spare height while the graph labels keep their measured height. Weather details grows on the left, and Sun and Moon grow on the right with fixed gaps between cards. The forecast buttons share the sidebar’s spare height and keep their contents centered. When Temperature uses the compact hourly strip, the lower cards take the main column’s spare height. The whole body scrolls when its minimum height exceeds the viewport.

Dashboard day buttons are mouse- and keyboard-activatable and render the selected date from the existing cache without initiating a request. Expanding preserves the date when available. Collapsing returns to Today when the Dashboard selection falls outside the five-day Overview range. City changes and entering Weather reset the date. When a selection is missing, both views prefer Today, and Dashboard can fall back to the first available day. The Dashboard metric is kept independently in the Weather page instance. Switching metrics resynchronizes the view through the ordinary cache eligibility checks.

On Today, the header shows the selected city’s local time after a centered dot when the city’s timezone is known and its UTC offset differs from the system timezone at the same instant. In Overview the time sits beside the city selector. In Dashboard it follows the date. Equivalent timezone identifiers and daylight saving are handled through those offsets. The time follows Isle’s 12/24-hour preference and uses the existing Weather clock and minute refresh, including the fixed time in Devkit simulations.

The city picker uses the GNOME Shell Weather location by default and offers configured GNOME World Clock cities with valid coordinates. It uses a separate Blur my Shell target when the current theme and integration permit it, with an opaque fallback. A missing location shows a prompt to set one in GNOME Weather or choose a World Clock city. With a location but no usable forecast, Overview shows a status message and Dashboard uses the placeholder layout.

## Components and execution

Paths below are relative to `gnome-extension/`.

| Component | Responsibility and dependencies |
| --- | --- |
| [`src/pages/weather.js`](../gnome-extension/src/pages/weather.js) | `WeatherPage` owns presentation, selection, provider response normalization, forecast slicing, Dashboard metric calculations, timers and orchestration. Its `SupplementCache` owns request eligibility, HTTP, response state, cache and simulation at the request entry point. Uses libsoup 3, Gio and GLib, GWeather for location and display units, and St, Clutter and Cairo for presentation. |
| [`src/weatherWidgets.js`](../gnome-extension/src/weatherWidgets.js) | Shared forecast buttons, conditions and detail cards, skeletons, pollen and peak summaries, and the Dashboard loading timeline. Uses St, Clutter and Cairo. |
| [`src/weatherGraph.js`](../gnome-extension/src/weatherGraph.js) | Shared temperature curve, scaling and thermal colors. Provides timestamp-aligned, naturally measured marker layout for temperature and other metrics. Uses Cairo, St, Clutter and Isle’s formatting and UI scaling helpers. |
| [`src/weather.js`](../gnome-extension/src/weather.js) and [`src/localSettings.js`](../gnome-extension/src/localSettings.js) | Access to the existing Shell Weather client, animated sky actor, and the fork’s weather tint and condition artwork. Uses Shell’s date menu, Clutter transitions and locally generated artwork. |
| [`src/cityWeather.js`](../gnome-extension/src/cityWeather.js), [`src/worldClocks.js`](../gnome-extension/src/worldClocks.js) and [`src/format.js`](../gnome-extension/src/format.js) | City-local day bounds via GLib, configured cities via GWeather and GSettings, and Isle’s time display conventions. |
| [`src/weatherAstronomy.js`](../gnome-extension/src/weatherAstronomy.js) | Offline calculations for Sun and Moon events, lunar phase and the solar profile. Operates on coordinates and UTC instants. |
| [`src/controller.js`](../gnome-extension/src/controller.js), [`src/expanded.js`](../gnome-extension/src/expanded.js) and [`src/pages/page.js`](../gnome-extension/src/pages/page.js) | Host the page, manage its activation and size transitions, and provide named timers and lifecycle cleanup. |

GNOME Shell starts asynchronous HTTP requests through libsoup. The response callback decodes JSON, validates and normalizes data, and updates the cache on the Shell thread. Day selection, unit conversion, daily aggregation, offline astronomy, actor layout, Cairo drawing, and animation updates also run in Shell. The existing Isle daemon provides other extension services. Weather’s backend operations currently execute entirely in the extension process.

## Providers and normalization

Weather issues separate HTTPS GETs for the selected location. Both ask for `timezone=auto` and `timeformat=unixtime`.

| Endpoint | Requested and normalized data |
| --- | --- |
| Open-Meteo `api.open-meteo.com/v1/forecast` | Seven days. Current and hourly temperature, apparent temperature, humidity, weather code, daylight flag, wind speed and bearing, and sea-level pressure. Hourly data also supplies dew point, visibility, gusts, precipitation probability and amount, and UV. Daily data supplies extrema, conditions, sunrise and sunset. |
| Open-Meteo `air-quality-api.open-meteo.com/v1/air-quality` | Five days of hourly European AQI. Requests alder, birch, grass, mugwort, olive and ragweed pollen only within the page’s coverage check of 30°–72° N and 25° W–45° E, using the rounded location. The pollen card considers Today and the next three days. |

Each response is accepted independently on HTTP 200 with a body of at most 250,000 bytes. The parsers convert columnar hourly arrays into sorted records containing a timestamp and the requested fields. Hourly timestamp arrays must contain 1 to 240 entries. Invalid timestamps are skipped and the last row for a duplicate timestamp wins. Responses with no valid timestamps fail, as does a weather response with no valid hourly temperature.

Missing, nonnumeric, nonfinite and out-of-range metrics become `null`. Validation includes field-specific bounds such as −100 to 80°C for temperatures, 0–100 for percentages, and integer weather codes from 0 to 99. Zero readings remain valid. Current weather is optional. When it has a valid timestamp, its dew point and visibility use the nearest hourly row within one hour. Valid daily arrays have at most seven entries and use the provider UTC offset to derive a date key. Invalid or missing daily fields remain unavailable independently of the hourly data.

For Today, the conditions header prefers a valid current temperature from the same city-local date within two hours of the page clock. It falls back to the valid hourly sample nearest now. A future day uses the valid sample nearest 13:00 city-local time. The high and low use provider daily values where available and fall back per field to the day’s sampled extrema. The daily icon prefers the provider’s daily weather code in daytime form. Hourly and conditions icons use the sample’s weather code and daylight flag.

Daily peaks use the maximum valid hourly value within the selected date for gusts, rain chance, hourly precipitation, UV and EU AQI. Pollen uses per-species daily maxima. Its compact card distinguishes unavailable coverage or data from a zero reading and shows up to three positive peaks. Incomplete air-quality results can still show AQI when pollen is missing.

### Units and time

- Provider forecast temperatures use Celsius, wind uses km/h, precipitation uses mm, and normalized pressure and visibility use hPa and meters. Humidity and rain probability use percent, wind direction uses degrees, pollen uses grains/m³, and UV and EU AQI are indices. The page displays visibility in kilometers.
- The temperature display follows GNOME’s resolved temperature unit, with Celsius fallback and Fahrenheit or Kelvin conversion where selected. Numeric labels that show whole degrees round after conversion. Overview’s graph geometry and color remain based on Celsius.
- Provider Unix seconds are normalized to UTC epoch milliseconds. The selected city's `GLib.TimeZone` governs date filtering and time labels. The GNOME Weather location uses the system zone when the location lacks one. Time labels follow Isle’s clock format.
- The date selection represents a city-local civil date. GLib constructs the selected midnight, following midnight and 13:00 in the city’s zone. Date slicing uses the half-open midnight-to-midnight interval, so daylight saving transitions can yield 23- or 25-hour days. Daily records are indexed separately by provider date using `utc_offset_seconds`. The rolling Overview window uses ten elapsed hours from now.

## Cache, request budget and refresh

The Weather page instance keeps up to 24 in-memory entries keyed by coordinates rounded to two decimals and by endpoint. Saving an entry moves it to the newest position. Weather and air requests can run concurrently, with at most one per endpoint for the active location. The Soup session is created on demand with a 15-second timeout.

| Rule | Current behavior |
| --- | --- |
| Freshness | Successful responses are fresh for at least 60 minutes. A longer `Cache-Control: max-age` or `Expires` extends freshness. |
| Cached fallback | Previously fetched rows remain eligible until the later of the freshness deadline and six hours after fetching. Stale data can render during refresh or failure and is marked as cached in Dashboard where applicable. |
| Request limits | Normal minimum spacing is 15 seconds per endpoint across locations. A manual city change can use a 3-second spacing once per endpoint, subject to freshness and other gates. At most 240 requests across both endpoints may start in a rolling 24-hour window per Weather page instance. Canceled requests count. |
| Failures | Transient failures retry after 5 minutes with exponential backoff capped at an hour. Default delays are 15 minutes for HTTP 429, 24 hours for 403 and 6 hours for other 4xx responses. A longer `Retry-After` wins. Throttling, refusal, or a positive `Retry-After` establishes endpoint-wide backoff across cities. |
| Cancellation | A location change or deactivation cancels in-flight requests, preserves existing entries and applies at least a 60-second cooldown to canceled entries. The cache aborts and drops its Soup session and ignores replies from invalidated request tokens. |

Weather checks eligibility on activation and at one-minute intervals while active. Location, relevant settings and clock changes, and request completion also trigger synchronization. If blocked work becomes eligible before the next minute tick, the page schedules one short wake-up. A fresh entry, an in-flight request and an inactive page need no eligibility timer. Deactivation stops the timers and detaches the shared GNOME location signal. Destruction clears the cache, request history and remaining signal handlers.

## Graphs, astronomy and animation

**Graphs.** The Cairo temperature graph plots all valid, distinct samples in timestamp order, spanning the first through last available hour. The curve uses elapsed time even across unequal gaps. Up to six timestamped labels are considered for the graph. The Clutter layout centers labels on their plotted samples and hides those that would clip or overlap. Overview centers the curve on the sampled temperature range and uses a minimum span of 8°C. Its color gradient anchors at blue at 0°C, pearl at 18°C and amber at 32°C, clamped outside the anchors. Dashboard uses the displayed unit and a minimum span of two display units, with colors relative to the sampled range. A flat range stays vertically centered.

Wind and Humidity draw curves and split at missing samples or gaps longer than 90 minutes. The wind scale uses the available peak with a floor of 1 km/h. Humidity and Rain chance use 0–100%, with Rain chance drawn as bars. Alternate graphs share the elapsed-time coordinate for marks and values. Each graph uses an empty-state label when it has no valid samples.

**Sun.** Dashboard plots the offline solar elevation for the selected city from local midnight to the next local midnight. The horizontal axis uses elapsed time, so a DST transition spans the actual 23 or 25 hours. The vertical axis is schematic. A fixed nonlinear mapping with a 16° reference gives more space to elevations near the horizon while preserving differences across seasons and locations. The plot fills the height allocated below the heading, with clearance for the marker glow. The fading horizon marks the −0.833° sea-level threshold used for offline rise/set and the Day or Night label. Today shows a marker at the current city-local position and highlights only the elapsed part of the current daylight or nighttime interval in gold or blue. An interval that started before midnight is highlighted from the left edge. The existing Weather refresh moves the marker and reuses the sampled trajectory for that city and date. Future dates show the predicted curve in muted tones with the event times and daylight duration.

Valid provider sunrise and sunset times for the selected city-local date take precedence individually in the labels and daylight duration. The labels use Isle’s time-format preference. Provider times can differ slightly from the plotted crossings because the offline model uses approximate orbital elements and a fixed horizon threshold. Missing events use offline crossings where available. **No event** indicates that the model found no crossing of that type on the date. Polar day and polar night show a full local day or zero daylight respectively. Without valid coordinates, the trajectory is unavailable and any valid provider event times still display. If the inputs cannot establish a duration, the footer shows **Daylight unavailable**. See the source for the orbital model attribution and approximation limits. [`weatherAstronomy.js`](../gnome-extension/src/weatherAstronomy.js)

**Moon.** The Moon card plots calculated lunar elevation over the selected city-local day, using elapsed time across DST changes and the same fixed elevation projection and scale as the Sun card. The Moon plot centers the projected curve vertically within its existing bounds. The fading horizon, marker and highlighted segment move by the same offset. Edge clearance keeps the guide, curve and marker glow visible, which can limit centering.

The offline orbital model supplies both the silver-blue curve and the refined rise and set times. Elevations are relative to the model’s approximate sea-level rise/set threshold, which accounts for lunar parallax, refraction and the size of the disk. Each missing crossing is shown as **No event**. On a day with no crossings, the curve can stay entirely above or below the horizon.

Today’s marker follows the existing minute refresh. The brighter stroke runs from the most recent crossing to the marker, or from the left edge when the interval began before midnight. **Above horizon** and **Below horizon** describe the calculated position. Actual visibility depends on conditions such as cloud cover, daylight and terrain. Future dates show the muted trajectory and event times. The schematic disk, phase name and illumination use the current Weather clock on Today, including the fixed clock in Devkit simulations. The existing minute refresh updates them in place. Future dates use city-local noon. The card displays the approximate illumination percentage to one decimal place.

**Animation and cleanup.** Overview and Dashboard reparent the shared sky actor and stop it before doing so. The sky plays only with an active Weather page, visible forecast data, a mapped icon, and both Isle and GNOME animations enabled. Changing artwork can stop and restart the sky. Stopping removes transitions, resets icon and flash properties and destroys particles. Dashboard’s loading pulse has its own timeline. It runs only for mapped, active loading placeholders and follows the GNOME animation setting. Deactivation and destruction stop both animation paths, and Cairo repaint handlers dispose of their drawing contexts.

## Network privacy and attribution

The active Weather location sends its coordinates rounded to two decimal places to the two Open-Meteo endpoints. The requests include the requested fields, units, time format, forecast length and an Isle Weather user agent. The provider can see the originating IP address as with any HTTPS request. The extension sends no city name, account identifier, or list of World Clock cities. It does not prefetch forecasts for unselected cities or invoke GNOME Weather’s forecast refresh on Isle’s behalf. GNOME’s own Weather client has its own lifecycle. Isle’s Weather forecast cache is process-local and in-memory.

Both presentations display **Data: Open-Meteo · CAMS ENSEMBLE** with a usable forecast.

## Devkit simulation and verification

Use the [Devkit scenario commands and catalog](DEVKIT.md#weather-simulation). The launcher validates the name and stages a matching JSON file as `isle-weather-fixture.json` in the private data directory. Simulation needs both the private-session marker and a scenario selection. Fixtures live under [`tests/fork/fixtures/weather/`](../tests/fork/fixtures/weather/).

Each fixture has a `scenario` matching its filename and an `outcome` of `forecast`, `loading` or `provider-failure`. A forecast includes a fixed `now` in Unix seconds, an Open-Meteo-shaped `weather` object with a zero `utc_offset_seconds`, and an `air` object with hourly arrays. The response timestamps encode local wall times on a UTC reference calendar. The simulator shifts the forecast timestamps and clock together by the selected city’s midnight offset before passing them through the live normalizers. The default city is Bucharest at a fixed UTC+02:00. The clock stays fixed in the viewer, including after switching to a configured city.

Simulation has its own cache state and takes the request path before it can create a Soup session, subscribe to the native location client or schedule live refreshes. Both presentations render from that state. Malformed or unnormalizable fixtures log an error and keep Weather unavailable in simulation. Loading and provider failure are deterministic session states.

The [regression runner and desktop acceptance checks](TESTING.md) cover provider normalization, DST, daily and rolling forecasts, date selection, graph geometry and colors, astronomy, animation, cache and request handling, and all 22 simulation fixtures. Use `clear-day` and `clear-night` to inspect the Sun and Moon markers and `midnight-crossing` to compare Today with a future date. Astronomy regressions cover horizon crossings, 23- and 25-hour days, and days with no crossings. Devkit startup, functional behavior, visual rendering, and normal viewer-close shutdown are separate desktop checks.

## Backend parity and planned work

The current JavaScript behavior above is the parity baseline. A future backend must preserve the normalized values, nulls and timestamps, independent weather and air outcomes, provider extrema and Sun event precedence, and city-local day and clock semantics. Preserve request eligibility, caching, stale data, budget, backoff and cancellation, including isolation from obsolete replies after a source change. Preserve deterministic fixture outcomes and a controllable clock for the offline regression suite.

GNOME Shell continues to own presentation, settings integration, date and metric interaction, and actor lifecycle under the planned extraction. The backend boundary and any Rust implementation still require a separate design and verification. Evaluate Shell responsiveness, CPU and memory use, process failure and cancellation, and transport overhead against this JavaScript baseline.
