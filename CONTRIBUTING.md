# Contributing to Isle

Thanks for helping! This guide covers how to build, test and send changes.
By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).
Security problems go privately to the maintainer; see
[SECURITY.md](SECURITY.md).

## Ground rules

- **The spec leads.** [`docs/product-spec.md`](docs/product-spec.md) defines
  how the island looks and behaves. If a change alters behaviour, update the
  spec in the same pull request.
- **Small details matter.** Every state change shows in the icon, not only in
  colour; disabled controls dim in place; nothing jumps. See "State details"
  in the spec.
- **Stay light.** No polling, no timers that run while nothing is visible, and
  animations that stop when they settle.
- **Logic goes in Rust.** The extension draws; rules that can be unit tested
  belong in `crates/isle-core`.
- **Nothing goes online unasked.** A feature that uses the network says so in
  [SECURITY.md](SECURITY.md#what-leaves-your-computer) in the same pull
  request, and can be turned off.
- **Isle's own words.** Describe Isle, its look and its settings in their own
  terms: no other operating system's names or comparisons in code, settings
  keys, UI text or docs.

## Building

```sh
cargo build                     # isle-core and isled
cargo build -p isle-shelf       # needs libgtk-4-dev
cargo build -p isle-whisper     # needs cmake, g++, libclang-dev; libvulkan-dev and glslc for the GPU
./install.sh                    # build and install for your user
```

## Checks

Run these before sending a pull request (CI runs the same). The workspace
includes `isle-shelf` and `isle-whisper`, so they need GTK 4
(`libgtk-4-dev`) and, for whisper.cpp, `cmake`, `g++`, `clang` with
`libclang-dev`, the Vulkan headers (`libvulkan-dev`) and `glslc`. Without
those, add `--exclude isle-shelf --exclude isle-whisper` to check the rest.

```sh
cargo fmt --all
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
npm ci && npx eslint                                  # the extension (eslint.config.mjs)
bash scripts/test-isle-regressions.sh                   # upstream and fork extension/Devkit checks
shellcheck get.sh install.sh uninstall.sh scripts/*.sh scripts/isle-charge-limit scripts/ci/*.sh packaging/aur/update.sh
cargo deny check                                      # advisories and licences (deny.toml)
```

CI also checks the code on the oldest Rust it supports (`rust-version` in
`Cargo.toml`: 1.88 for isle-core and isled, 1.92 for isle-shelf), builds the
release packages, and installs each into a headless GNOME Shell on Ubuntu
24.04 and Fedora 42, failing on any `JS ERROR` or if `isled` never starts.
Run that smoke test locally with Docker after `scripts/package.sh`:

```sh
docker run --rm -v "$PWD:/src:ro" ubuntu:24.04 /src/scripts/ci/smoke-test.sh /src/dist/isle-<version>-x86_64-linux.tar.gz
```

## Trying the extension without logging out

Start the fork’s private GNOME Shell Devkit from the project root:

```sh
python3 scripts/devkit.py
```

Devkit stages the current extension for each launch and retains the session log.
See [Devkit](docs/DEVKIT.md) for dependencies and diagnostic modes and
[testing](docs/TESTING.md) for desktop checks.

The extension supports GNOME Shell 46 to 51. Keep Shell-version differences in
`gnome-extension/src/compat.js` and check a change on the oldest and newest
supported versions where available.

## Code style

- Rust: `rustfmt` defaults, `clippy` clean, doc comments on public items.
- JavaScript: GNOME Shell's style (4 spaces, single quotes, ES modules);
  match the surrounding code.
- Comments explain *why*, not *what*.
- Every source file starts with `SPDX-License-Identifier: GPL-3.0-or-later`.

## Commits and pull requests

- One topic per pull request: two fixes are two pull requests, so each can be
  reviewed, tested and taken on its own. Describe what changed and how you
  tested it.
- When `main` moves on, rebase on it rather than merging it in.
- For visual changes, include screenshots, and try them on GNOME 46 and the
  newest GNOME Shell (nested, or in a virtual machine). Pictures in the
  README are webp, cropped to the island in its glass look, in `docs/images/`.
- Your commits keep your name. What ships is credited in the changelog
  ("Thanks to @you") and you are listed under
  [Contributors](README.md#contributors) in the README.
- By contributing you agree that your work is licensed under the
  GPL-3.0-or-later, like the rest of Isle.

## Releasing

1. Move the `[Unreleased]` notes in `CHANGELOG.md` under a new version and
   date, and set that version in `Cargo.toml` and in
   `gnome-extension/metadata.json` (`version-name`).
2. Commit, then tag and push: `git tag -a v1.2.3 -m "Isle 1.2.3"` and
   `git push origin main v1.2.3`.
3. The Release workflow checks that `Cargo.toml`, `metadata.json` and the
   changelog are at the tag's version, then builds
   `isle-1.2.3-x86_64-linux.tar.gz` with the programs ready-built, and from
   it `isle_1.2.3_amd64.deb` and `isle-1.2.3-1.x86_64.rpm`, each with a
   build provenance attestation. It
   attaches them and their checksums to the tag's GitHub release, which
   `get.sh` installs from, with the changelog's section as the notes.
4. Point the AUR package at the release: `packaging/aur/update.sh 1.2.3`,
   commit `packaging/aur/` here, then push `PKGBUILD` and `.SRCINFO` to the
   AUR's `isle-bin`.

`scripts/package.sh` builds the tarball locally, in `dist/`, and
`scripts/package-system.sh dist/isle-….tar.gz` the .deb and .rpm from it
(it needs `dpkg-dev`, `rpm` and `file`).
