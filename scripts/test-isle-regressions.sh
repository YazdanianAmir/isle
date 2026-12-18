#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

for tool in node gjs glib-compile-schemas python3 dbus-run-session dbus-send; do
    command -v "$tool" >/dev/null || { printf 'Missing regression dependency: %s\n' "$tool" >&2; exit 1; }
done

node --experimental-default-type=module --test tests/extension/*.test.js tests/fork/*.test.mjs
glib-compile-schemas --strict --dry-run gnome-extension/schemas
for test_file in tests/extension/*.gjs.js tests/fork/*.gjs.js; do
    GSETTINGS_BACKEND=memory gjs -m "$test_file"
done
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/fork -p 'test_*.py' -v
