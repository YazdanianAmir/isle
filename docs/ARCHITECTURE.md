# Fork architecture

`custom-js` contains the Isle 1.7.3 extension customizations. `main` follows upstream. The GNOME Shell code and schema are in `gnome-extension/`. The existing Rust daemon supplies Isle’s D-Bus interfaces.

| Source | Responsibility |
|---|---|
| `src/pages/calendar.js`, `src/expanded.js`, `stylesheet.css` | Native Calendar sizes, aligned month grid and point-size typography |
| Weather modules | JavaScript presentations and backend behavior. See the [Weather reference](WEATHER.md) for module responsibilities. |
| `src/island.js`, `src/controller.js` | BMS target and acknowledgment, native fallback, settings and Shell lifecycle |
| `src/voice.js`, `src/clipboard.js`, `src/thumbnails.js`, `src/widgets.js` | Cancelled operations, stream cleanup, atomic thumbnail writes and cover caching |

For Glass + Pill, Isle delegates blur once BMS acknowledges the target with `bms-popup-blurred`. Missing acknowledgment, Notch, and a disabled integration retain the native rendering path. The Weather city picker has a separate target and an opaque fallback. Both use BMS’s normal Popups pipeline and preferences. The controller applies changes to the integration setting through the island’s theme refresh, which also updates the picker.

The controller owns the open island’s pin state. The shared navigation bar displays it and requests changes. While pinned, Isle stays expanded on the active page and page data continues to update. Short-lived peeks such as song changes and status alerts are discarded, including any already queued when pinning. Critical app alerts can wait even if the app marks them transient. The queue drops withdrawn and already-read notifications while pinned, and alerts are checked again for freshness where supported before display. Agent permission prompts use the existing terminal fallback while pinned. Deadlines for events and other time-sensitive alerts still apply. Explicit close and fullscreen hiding clear the pin. Locking the session tears down Isle and clears its queue.

Before displaying a low-battery alert held by the pin, Isle checks isled’s current battery state and uses the latest level. The laptop must still be unplugged and low, or the Bluetooth device must still be connected and low. The Devices tab shows current Bluetooth levels when enabled. Battery alerts themselves wait until the pinned view closes.

The fork disables the upstream updater at the extension level. About shows a status row, and the Shell suppresses upstream update alerts. Each time the D-Bus update interface gets an owner, the Shell requests `SetEnabled(false)` through the existing proxy. The update preferences and daemon API are retained. A daemon without the expected interface or method can still serve its other interfaces.

The [regression runner](TESTING.md) reads this working copy. [Devkit](DEVKIT.md) gives each launch its own source copy, schema, settings and session services. The configuration kit retains the original templates, transaction history and rollback tests.
