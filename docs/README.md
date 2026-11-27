# Isle fork development

The `custom-js` branch carries the local Isle extension. For development, run the regression runner and preview the current checkout in GNOME Devkit.

```bash
bash scripts/test-isle-regressions.sh
python3 scripts/devkit.py
```

- [Architecture](ARCHITECTURE.md) describes the fork’s source layout and BMS integration.
- [Testing](TESTING.md) lists the regression coverage and desktop acceptance checks.
- [Devkit](DEVKIT.md) describes working-copy staging, requirements, and diagnostic modes.
- [Weather](WEATHER.md) specifies current Weather behavior and the reference for backend parity.
- [Roadmap](ROADMAP.md) tracks pending verification and development work.

The upstream [installation guide](install.md), [product spec](product-spec.md) and [D-Bus API](dbus-api.md) remain available. The original configuration kit retains the historical migration and recovery workflow.
