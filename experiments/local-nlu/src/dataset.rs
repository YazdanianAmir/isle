// SPDX-License-Identifier: GPL-3.0-or-later

use std::io::Read;

use serde::Deserialize;

use crate::recognition::RecognitionOutcome;

const VERSION: u32 = 1;

/// Fixture data for a recognition engine and catalog.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Example {
    pub text: String,
    pub category: String,
    pub expected: RecognitionOutcome,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Dataset {
    version: u32,
    examples: Vec<Example>,
}

/// Load JSON examples with complete expected outcome and parameter values.
pub fn load(reader: impl Read) -> Result<Vec<Example>, String> {
    let dataset: Dataset = serde_json::from_reader(reader).map_err(|err| err.to_string())?;
    if dataset.version != VERSION {
        return Err(format!(
            "unsupported dataset version {} (expected {VERSION})",
            dataset.version
        ));
    }
    Ok(dataset.examples)
}

#[cfg(test)]
mod tests {
    use super::load;

    #[test]
    fn rejects_incompatible_dataset_shape() {
        for data in [
            r#"{"version":2,"examples":[]}"#,
            r#"{"version":1,"examples":[{"text":"lock","category":"basic"}]}"#,
            r#"{"version":1,"examples":[{"text":"volume set 200","category":"level","expected":{"outcome":"recognized","intention":{"intent":"volume","adjustment":{"kind":"set","level":200}}}}]}"#,
        ] {
            assert!(load(data.as_bytes()).is_err(), "{data}");
        }
    }
}
