#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
cd "$(dirname "$0")/.."
revision=389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da
if [ -e models/potion ] || [ -L models/potion ]; then
    echo "models/potion already exists" >&2
    exit 1
fi
mkdir -p models
dir=$(mktemp -d models/.potion.XXXXXX)
trap 'rm -rf "$dir"' EXIT
for file in config.json tokenizer.json model.safetensors; do
    curl --fail --silent --show-error --location --proto '=https' --retry 2 \
      "https://huggingface.co/minishlab/potion-base-2M/resolve/$revision/$file" -o "$dir/$file"
done
(
    cd "$dir"
    sha256sum -c - <<'CHECKSUMS'
b2a89173391ca774c2d7323090a993a9a1553faa5b40eb37bb7cec6685fbea47  config.json
e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50  tokenizer.json
f95ffde02ad06f63ae38eb9d400038cd5ccaf8411ec3cb650c6025113f96cbb8  model.safetensors
CHECKSUMS
)
mv -T --no-clobber "$dir" models/potion
