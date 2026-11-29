// SPDX-License-Identifier: GPL-3.0-or-later
//! Local Potion embeddings, prototype scoring and independent evidence checks.
use crate::{
    catalog::Catalog,
    grammar::GrammarRecognizer,
    intent::SwitchState::{Disable, Enable},
    number::parse_percent,
    recognition::{
        Ambiguity, Candidate, IntentRecognizer, Proposal,
        ProposedAdjustment::{Decrease, Increase, Set},
        RecognitionOutcome, Rejection, resolve_proposal,
    },
};
use model2vec_rs::model::StaticModel;
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, HashSet},
    path::Path,
};

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Pool {
    Nearest,
    Centroid,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config {
    pub pool: Pool,
    pub mask: bool,
    pub min_score: f32,
    pub min_margin: f32,
}

#[derive(Deserialize)]
struct Training {
    example_apps: HashSet<String>,
    utterances: BTreeMap<String, Vec<String>>,
}
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Baseline,
    Hybrid,
    Evidence,
    RevisedHybrid,
    Linear,
}

#[derive(Deserialize)]
struct Linear {
    weights: BTreeMap<String, Vec<f32>>,
    min_score: f32,
    min_margin: f32,
}

pub struct Semantic<'a> {
    model: StaticModel,
    prototypes: BTreeMap<String, Vec<Vec<f32>>>,
    names: HashSet<String>,
    config: Config,
    catalog: &'a Catalog,
    mode: Mode,
    linear: Option<Linear>,
}

fn dot(a: &[f32], b: &[f32]) -> f32 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

#[derive(Default, Serialize)]
struct Evidence<'a> {
    app: Option<&'a str>,
    level: Option<&'a str>,
    framed: String,
}

/// Consume complete, non-overlapping catalog and numeric spans. Prefer the longest
/// span at a position so "seventy five percent" stays a single parameter.
fn extract<'a>(text: &'a str, names: &HashSet<String>) -> Option<Evidence<'a>> {
    let text = text.trim();
    let words: Vec<_> = text.split_whitespace().collect();
    if words.is_empty() || words.len() > 32 {
        return None;
    }
    let mut e = Evidence::default();
    let mut frame = Vec::new();
    let mut i = 0;
    while i < words.len() {
        let mut end = i + 1;
        let mut replacement = None;
        for j in (i + 1..=words.len()).rev() {
            let start = words[i].as_ptr() as usize - text.as_ptr() as usize;
            let stop = words[j - 1].as_ptr() as usize - text.as_ptr() as usize + words[j - 1].len();
            let raw = &text[start..stop];
            let span = if j == words.len() {
                raw.trim_end_matches(['.', '!', '?', ','])
            } else {
                raw.trim_end_matches(',')
            };
            let name = [raw, span].into_iter().find(|s| {
                names.contains(
                    &s.split_whitespace()
                        .collect::<Vec<_>>()
                        .join(" ")
                        .to_lowercase(),
                )
            });
            if let Some(name) = name {
                if e.app.replace(name).is_some() {
                    return None;
                }
                replacement = Some("application");
                end = j;
                break;
            }
            if parse_percent(span).is_ok() {
                if e.level.replace(span).is_some() {
                    return None;
                }
                replacement = Some("level");
                end = j;
                break;
            }
        }
        frame.push(
            replacement
                .unwrap_or(if i + 1 == words.len() {
                    words[i].trim_end_matches(['.', '!', '?'])
                } else {
                    words[i]
                })
                .trim_end_matches(',')
                .to_lowercase(),
        );
        i = end;
    }
    e.framed = frame.join(" ");
    Some(e)
}

// A short imperative with a single domain and direction is eligible. Extra
// content words (conditions, reported clauses, second objects) cause abstention.
fn grounded<'a>(label: &str, e: &Evidence<'a>) -> Option<Candidate<'a>> {
    let raw = e.framed.replace("do not disturb", "dnd");
    let mut phrase = raw.as_str();
    for prefix in ["could you ", "can you ", "would you ", "will you "] {
        if let Some(s) = phrase.strip_prefix(prefix) {
            phrase = s;
            break;
        }
    }
    phrase = phrase.strip_prefix("please ").unwrap_or(phrase);
    for suffix in [" please", " for me", " now"] {
        phrase = phrase.strip_suffix(suffix).unwrap_or(phrase);
    }
    let mut words = phrase.split_whitespace();
    let verb = words.next()?;
    let content: Vec<_> = words
        .filter(|w| {
            !matches!(
                *w,
                "a" | "the" | "my" | "this" | "little" | "things" | "at" | "to"
            )
        })
        .collect();
    let has = |set: &[&str]| content.iter().any(|w| set.contains(w));
    let within = |set: &[&str]| content.iter().all(|w| set.contains(w));
    let app = e.app;
    if let Some(name) = app {
        if e.level.is_some() || !within(&["application", "up", "down", "using"]) {
            return None;
        }
        return match (label, verb) {
            ("open_app", "open" | "start" | "launch" | "load" | "run" | "bring")
                if !has(&["down"]) =>
            {
                Some(Candidate::OpenApp(name))
            }
            ("close_app", "close" | "exit" | "quit" | "shut") if !has(&["up"]) => {
                Some(Candidate::CloseApp(name))
            }
            _ => None,
        };
    }
    let volume = ["volume", "sound", "speaker", "audio", "playback"];
    let brightness = [
        "brightness",
        "backlight",
        "screen",
        "display",
        "monitor",
        "intensity",
    ];
    let up = ["up", "louder", "brighter"];
    let down = ["down", "softer", "quieter", "dimmer", "darker"];
    let audio = label.starts_with("volume_");
    if audio || label.starts_with("brightness_") {
        let domain = if audio { &volume[..] } else { &brightness[..] };
        let inc = if audio {
            &["raise", "boost", "increase", "amplify"][..]
        } else {
            &["raise", "increase", "brighten"][..]
        };
        let dec = if audio {
            &["lower", "reduce", "soften"][..]
        } else {
            &["lower", "reduce", "dim", "darken"][..]
        };
        let upward = if audio {
            &["up", "louder"][..]
        } else {
            &["up", "brighter"][..]
        };
        let downward = if audio {
            &["down", "softer", "quieter"][..]
        } else {
            &["down", "dimmer", "darker"][..]
        };
        if !(has(domain) || audio && has(&["louder", "quieter"])) {
            return None;
        }
        if content.iter().any(|w| {
            !domain.contains(w) && !upward.contains(w) && !downward.contains(w) && *w != "level"
        }) {
            return None;
        }
        let value = match label.split_once('_')?.1 {
            "set"
                if matches!(verb, "set" | "adjust" | "change" | "put" | "turn")
                    && (phrase.contains(" to level") || phrase.contains(" at level"))
                    && !(has(&up) && has(&down))
                    && (!has(&up) && !has(&down) || phrase.contains(" to ")) =>
            {
                Set(e.level?)
            }
            "up" if e.level.is_none()
                && !has(&down)
                && (inc.contains(&verb) || matches!(verb, "turn" | "make") && has(upward)) =>
            {
                Increase
            }
            "down"
                if e.level.is_none()
                    && !has(&up)
                    && (dec.contains(&verb)
                        || matches!(verb, "turn" | "make") && has(downward)) =>
            {
                Decrease
            }
            _ => return None,
        };
        return Some(if audio {
            Candidate::Volume(value)
        } else {
            Candidate::Brightness(value)
        });
    }
    if e.level.is_some() {
        return None;
    }
    if label == "lock"
        && matches!(verb, "lock" | "secure")
        && !content.is_empty()
        && within(&["workstation", "desktop", "computer", "screen", "session"])
    {
        return Some(Candidate::LockScreen);
    }
    if label == "screenshot"
        && matches!(verb, "take" | "show" | "bring" | "open")
        && (has(&["screenshot"]) || phrase.contains("screen capture"))
        && (verb == "take" || has(&["tool", "tools", "interface", "controls"]))
        && within(&[
            "up",
            "screen",
            "capture",
            "screenshot",
            "tools",
            "tool",
            "interface",
            "controls",
        ])
    {
        return Some(Candidate::OpenScreenshotInterface);
    }
    let dark = label.starts_with("dark_");
    if dark
        && !(has(&["dark", "light"])
            && within(&[
                "dark",
                "light",
                "theme",
                "mode",
                "appearance",
                "colors",
                "on",
                "off",
            ]))
    {
        return None;
    }
    if !(dark
        || label.starts_with("dnd_") && has(&["dnd"]) && within(&["dnd", "mode", "on", "off"]))
    {
        return None;
    }
    let enable = matches!(verb, "enable" | "activate" | "use")
        || matches!(verb, "switch" | "turn") && has(&["on"]);
    let disable = matches!(verb, "disable" | "deactivate")
        || matches!(verb, "switch" | "turn") && has(&["off"]);
    if enable == disable
        || enable && has(&["off"])
        || disable && has(&["on"])
        || has(&["dark"]) && has(&["light"])
    {
        return None;
    }
    if has(&["light"]) && verb != "use" {
        return None;
    }
    let on = enable ^ has(&["light"]);
    if on != label.ends_with("_on") {
        return None;
    }
    let state = Some(if on { Enable } else { Disable });
    Some(if dark {
        Candidate::DarkMode(state)
    } else {
        Candidate::Dnd(state)
    })
}

impl<'a> Semantic<'a> {
    pub fn load(
        dir: &Path,
        catalog: &'a Catalog,
        config: Config,
        mode: Mode,
    ) -> Result<Self, String> {
        if mode == Mode::Linear && !config.mask {
            return Err("linear weights require masked embeddings".into());
        }
        if !dir.is_dir() {
            return Err(format!("missing local model directory {}", dir.display()));
        }
        // Pin all runtime inputs, including tokenizer and config. Prevent the
        // loader from accepting a damaged or structurally different checkpoint.
        if !(0.0..=1.0).contains(&config.min_score) || !(0.0..=2.0).contains(&config.min_margin) {
            return Err("invalid semantic thresholds".into());
        }
        fn verified(dir: &Path, file: &str, expected: &str) -> Result<Vec<u8>, String> {
            use sha2::{Digest, Sha256};
            let bytes = std::fs::read(dir.join(file)).map_err(|e| format!("{file}: {e}"))?;
            if format!("{:x}", Sha256::digest(&bytes)) != expected {
                return Err(format!("invalid checksum for {file}"));
            }
            Ok(bytes)
        }
        let model = StaticModel::from_bytes(
            verified(
                dir,
                "tokenizer.json",
                "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50",
            )?,
            verified(
                dir,
                "model.safetensors",
                "f95ffde02ad06f63ae38eb9d400038cd5ccaf8411ec3cb650c6025113f96cbb8",
            )?,
            verified(
                dir,
                "config.json",
                "b2a89173391ca774c2d7323090a993a9a1553faa5b40eb37bb7cec6685fbea47",
            )?,
            Some(true),
        )
        .map_err(|e| e.to_string())?;
        let training: Training =
            serde_json::from_str(include_str!("../datasets/semantic-training.json"))
                .map_err(|e| e.to_string())?;
        let train_names = training.example_apps;
        let mut prototypes = BTreeMap::new();
        for (label, texts) in training.utterances {
            let mut vectors = Vec::new();
            for text in texts {
                let input = if config.mask {
                    extract(&text, &train_names)
                        .map(|e| e.framed)
                        .unwrap_or(text)
                } else {
                    text
                };
                vectors.push(model.encode_single(&input));
            }
            if matches!(config.pool, Pool::Centroid) {
                let mut centroid = vec![0.; model.dim()];
                for v in &vectors {
                    for (sum, x) in centroid.iter_mut().zip(v) {
                        *sum += x
                    }
                }
                let norm = dot(&centroid, &centroid).sqrt();
                for x in &mut centroid {
                    *x /= norm
                }
                vectors = vec![centroid];
            }
            prototypes.insert(label, vectors);
        }
        let linear = if mode == Mode::Linear {
            let head: Linear =
                serde_json::from_str(include_str!("../datasets/quality-linear.json"))
                    .map_err(|error| error.to_string())?;
            if !head.weights.keys().eq(prototypes.keys())
                || head
                    .weights
                    .values()
                    .any(|row| row.len() != model.dim() + 1)
                || !head.min_score.is_finite()
                || !(0.0..).contains(&head.min_margin)
            {
                return Err("invalid linear classifier".into());
            }
            Some(head)
        } else {
            None
        };
        Ok(Self {
            model,
            config,
            prototypes,
            names: catalog.names().collect(),
            catalog,
            mode,
            linear,
        })
    }
    /// Export the same masked embedding used for inference, for offline training.
    pub fn embedding(&self, text: &str) -> Option<Vec<f32>> {
        if text.len() > 512 {
            return None;
        }
        let e = extract(text, &self.names)?;
        Some(
            self.model
                .encode_single(if self.config.mask { &e.framed } else { text }),
        )
    }

    fn classify<'b>(&self, text: &'b str, explain: bool) -> (Proposal<'b>, serde_json::Value) {
        use serde_json::json;
        let grammar = if matches!(self.mode, Mode::Hybrid | Mode::RevisedHybrid) {
            let proposal = GrammarRecognizer.propose(text);
            let outcome = resolve_proposal(proposal.clone(), text, self.catalog);
            let retry = self.mode == Mode::RevisedHybrid && lexical_retry(&outcome);
            if outcome != RecognitionOutcome::Unsupported && !retry {
                return (
                    proposal,
                    json!({"route":"grammar","stage":"grammar","grammar_outcome":outcome}),
                );
            }
            retry.then_some((proposal, outcome))
        } else {
            None
        };

        let (proposal, mut trace) = self.classify_semantic(text, explain);
        if let Some((original, outcome)) = grammar {
            trace["grammar_outcome"] = json!(outcome);
            // Reinterpret a lexical guard only if a complete, independently
            // grounded app or setting candidate passes the same shared guards.
            if matches!(
                proposal,
                Proposal::Candidate(
                    Candidate::OpenApp(_) | Candidate::CloseApp(_) | Candidate::Dnd(_)
                )
            ) && matches!(
                resolve_proposal(proposal.clone(), text, self.catalog),
                RecognitionOutcome::Recognized { .. }
            ) {
                trace["route"] = json!("semantic_recovered");
            } else {
                trace["semantic_stage"] = trace["stage"].clone();
                trace["route"] = json!("grammar");
                trace["stage"] = json!("grammar");
                return (original, trace);
            }
        }
        (proposal, trace)
    }

    fn classify_semantic<'b>(
        &self,
        text: &'b str,
        explain: bool,
    ) -> (Proposal<'b>, serde_json::Value) {
        use serde_json::json;
        let Some(e) = (text.len() <= 512)
            .then(|| extract(text, &self.names))
            .flatten()
        else {
            return (
                Proposal::NoMatch,
                json!({"route":"semantic","stage":"extraction","reason":"empty, oversized, or multiple spans"}),
            );
        };
        let vector = self
            .model
            .encode_single(if self.config.mask { &e.framed } else { text });
        let (mut scores, min_score, min_margin) = if let Some(head) = &self.linear {
            (
                head.weights
                    .iter()
                    .map(|(label, row)| (label.as_str(), dot(&vector, row) + row[vector.len()]))
                    .collect::<Vec<_>>(),
                head.min_score,
                head.min_margin,
            )
        } else {
            (
                self.prototypes
                    .iter()
                    .map(|(label, vs)| {
                        (
                            label.as_str(),
                            vs.iter().map(|v| dot(&vector, v)).fold(-1., f32::max),
                        )
                    })
                    .collect(),
                self.config.min_score,
                self.config.min_margin,
            )
        };
        scores.sort_by(|a, b| b.1.total_cmp(&a.1));
        let (label, score) = scores[0];
        let margin = score - scores[1].1;
        let candidate = grounded(label, &e);
        let improves_evidence = !matches!(self.mode, Mode::Baseline | Mode::Hybrid);
        let needs_property =
            improves_evidence && candidate.is_some() && !has_digital_property(label, &e.framed);
        let stage = if label == "unsupported" {
            "unsupported_class"
        } else if candidate.is_none() {
            if matches!(label, "open_app" | "close_app") && e.app.is_none() {
                "application_span"
            } else if label.ends_with("_set") && e.level.is_none() {
                "level_span"
            } else {
                "directive"
            }
        } else if score < min_score {
            "score"
        } else if margin <= 0.0 || margin < min_margin {
            "margin"
        } else if needs_property {
            "property"
        } else {
            "validation"
        };
        let proposal = if stage == "validation" {
            candidate.map_or(Proposal::NoMatch, Proposal::Candidate)
        } else {
            Proposal::NoMatch
        };
        let resolved = candidate
            .filter(|_| explain)
            .map(|c| resolve_proposal(Proposal::Candidate(c), text, self.catalog));
        (
            proposal,
            json!({"route":"semantic","label":label,"score":score,"runner_up":scores[1],
            "score_kind":if self.linear.is_some() {"logit"}else{"cosine"},
            "margin":margin,"min_score":min_score,"min_margin":min_margin,"app_span":e.app,
            "level_span":e.level,"frame":e.framed,"grounded":candidate.is_some(),"stage":stage,
            "digital_property":explain.then(|| has_digital_property(label, &e.framed)),
            "candidate_outcome":resolved}),
        )
    }
}

fn lexical_retry(outcome: &RecognitionOutcome) -> bool {
    matches!(
        outcome,
        RecognitionOutcome::Rejected {
            reason: Rejection::Negated | Rejection::UnknownApplication
        } | RecognitionOutcome::Ambiguous {
            ambiguity: Ambiguity::Alternatives
        }
    )
}

/// Generic spatial verbs require a property. A comparative or a verb like
/// "dim" can itself identify the property when the domain already matches.
fn has_digital_property(label: &str, frame: &str) -> bool {
    let cues: &[&str] = if label.starts_with("volume_") {
        &[
            "volume", "sound", "audio", "playback", "louder", "quieter", "softer", "amplify",
            "soften",
        ]
    } else if label.starts_with("brightness_") {
        &[
            "brightness",
            "backlight",
            "brighter",
            "dimmer",
            "darker",
            "brighten",
            "dim",
            "darken",
        ]
    } else {
        return true;
    };
    frame.split_whitespace().any(|word| cues.contains(&word))
}

impl IntentRecognizer for Semantic<'_> {
    fn propose<'a>(&self, text: &'a str) -> Proposal<'a> {
        self.classify(text, false).0
    }
    fn explain<'a>(&self, text: &'a str) -> (Proposal<'a>, Option<serde_json::Value>) {
        let (p, d) = self.classify(text, true);
        (p, Some(d))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grounding_preserves_case_and_punctuation_of_known_apps() {
        let names = HashSet::from(["yes but no.".to_owned(), "c++ sketch".to_owned()]);
        let original = "Could you run Yes But No. for me?";
        let e = extract(original, &names).unwrap();
        assert_eq!(e.app, Some("Yes But No."));
        assert_eq!(e.framed, "could you run application for me");
        assert_eq!(
            grounded("open_app", &e),
            Some(Candidate::OpenApp(e.app.unwrap()))
        );
        assert_eq!(grounded("close_app", &e), None);
        assert!(extract("Run Yes But No. and C++ Sketch", &names).is_none());

        let punctuated = extract("Run Yes But No.", &names).unwrap();
        assert_eq!(punctuated.app, Some("Yes But No."));
    }

    #[test]
    fn grounding_requires_direction_and_absolute_target_evidence() {
        let names = HashSet::new();
        for (text, label, expected) in [
            (
                "Turn the volume down to twenty percent",
                "volume_set",
                Some(Candidate::Volume(Set("twenty percent"))),
            ),
            ("Turn the volume down by twenty percent", "volume_set", None),
            (
                "Turn the volume down by twenty percent",
                "volume_down",
                None,
            ),
            ("Turn the volume up", "volume_down", None),
            ("Turn the volume down", "volume_up", None),
            ("Turn off Do Not Disturb", "dnd_on", None),
            (
                "Turn off Do Not Disturb",
                "dnd_off",
                Some(Candidate::Dnd(Some(Disable))),
            ),
            ("Don't turn off Do Not Disturb", "dnd_off", None),
            ("Lock the screen if I leave", "lock", None),
        ] {
            let e = extract(text, &names).unwrap();
            assert_eq!(grounded(label, &e), expected, "{text}");
        }
    }
}

#[cfg(test)]
mod quality_tests {
    use super::*;

    #[test]
    fn generic_direction_needs_evidence_of_a_digital_property() {
        for (label, text, expected) in [
            ("brightness_up", "raise the monitor", false),
            ("brightness_up", "raise the monitor brightness", true),
            ("brightness_down", "dim the monitor", true),
            ("brightness_up", "make the display brighter", true),
            ("volume_down", "lower my speaker", false),
            ("volume_down", "lower my speaker volume", true),
            ("volume_down", "make the audio quieter", true),
        ] {
            assert_eq!(has_digital_property(label, text), expected, "{text}");
        }
    }
}
