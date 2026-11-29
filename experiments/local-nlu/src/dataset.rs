// SPDX-License-Identifier: GPL-3.0-or-later

use std::io::Read;

use serde::Deserialize;

use crate::{
    catalog::Catalog,
    intent::Intent,
    recognition::{Ambiguity, RecognitionOutcome},
};

const VERSION: u32 = 1;

/// Fixture data for a recognition engine and catalog.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Example {
    pub text: String,
    pub category: String,
    pub expected: RecognitionOutcome,
    #[serde(default, rename = "metadata")]
    _metadata: Option<serde_json::Map<String, serde_json::Value>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Dataset {
    version: u32,
    #[serde(default, rename = "provenance")]
    _provenance: Option<serde_json::Map<String, serde_json::Value>>,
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

/// Check that each labeled application identity exists in the supplied catalog.
pub fn validate_catalog(examples: &[Example], catalog: &Catalog) -> Result<(), String> {
    for (index, example) in examples.iter().enumerate() {
        let (targets, running) = match &example.expected {
            RecognitionOutcome::Recognized {
                intention: Intent::OpenApp { application },
            } => (std::slice::from_ref(application), false),
            RecognitionOutcome::Recognized {
                intention: Intent::CloseApp { application },
            } => (std::slice::from_ref(application), true),
            RecognitionOutcome::Ambiguous {
                ambiguity: Ambiguity::Applications { candidates },
            } => (candidates.as_slice(), false),
            _ => continue,
        };
        for target in targets {
            if !catalog.contains_target(target, running) {
                return Err(format!(
                    "example {}: application {:?} does not match the catalog identity or running status",
                    index + 1,
                    target.desktop_id
                ));
            }
        }
    }
    Ok(())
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
