// SPDX-License-Identifier: GPL-3.0-or-later
// Frozen M8.1c checkpoint identity from M11/M12.1 evidence.
pub const LABELS: [&str; 18] = ["open_app", "close_app", "volume_set", "volume_up", "volume_down", "brightness_set", "brightness_up", "brightness_down", "dark_on", "dark_off", "dnd_on", "dnd_off", "screenshot", "lock", "unsupported", "non_actionable", "ambiguous", "missing_parameters"];
pub const FILES: [(&str, &str); 7] = [
    ("config.json", "7ffdd0e0b12b6a0fdf421207dde32bda49881967e6a4f2fe59934927c6935a97"),
    ("model.safetensors", "3ca9889d76161c156bf4e026dbfcff99d239899e3d12ba7eef7f493ba6c40ce2"),
    ("tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"),
    ("vocab.txt", "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3"),
    ("tokenizer_config.json", "ccb4eb21a03e1442ee5c3f85431b9c307960a04579942537d74778dc8080a48c"),
    ("special_tokens_map.json", "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a"),
    ("gate.json", "5e5b8c6dcc690e25ed5ab2a410e4260b6c3ccb285f3ae22ac772c080a900809d"),
];
