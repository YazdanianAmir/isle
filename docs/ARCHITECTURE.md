# Weather integration architecture

`custom-js-weather` is based on upstream Isle 1.8.6 (`6d86c1755d3e33ee14f47f5c823ce18f2c953779`). The earlier implementation on `custom-js` is the reference for Weather behavior. This integration is implemented and awaiting [regression and desktop verification](TESTING.md).

Weather is a GNOME Shell page implemented in JavaScript. The upstream controller creates it through the ordinary page factory, and the pager supplies tab availability, order, navigation, activation and the shared size presets. Dashboard expansion requests extra height using the upstream page signal. The controller supplies the remaining display height and the Dashboard scrolls when the full layout exceeds that space. The native tab icons and Text Size logic account for the added tab.

The page observes the GNOME location client while active and reuses upstream World Clocks and time formatting. It owns the asynchronous forecast and air quality requests, cache and selected-city state. Weather-specific styles follow the upstream stylesheet’s CSS-pixel scaling. The city picker uses the theme’s opaque surface within the island’s native blur. See the [Weather reference](WEATHER.md) for provider behavior, lifecycle and the JavaScript module boundaries.

The Rust daemon, D-Bus interfaces and release tooling follow upstream. Weather requests go directly from the Shell extension to Open-Meteo. The [private Devkit launcher](DEVKIT.md) stages the working extension source and its schema, keeps settings and runtime state isolated, and uses installed compatible daemon and ShelfWindow binaries through private activation. Weather simulations run through the same normalization and rendering code using a staged fixture.
