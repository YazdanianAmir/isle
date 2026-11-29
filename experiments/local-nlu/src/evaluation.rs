// SPDX-License-Identifier: GPL-3.0-or-later

//! Score exact outcomes and measure the shared recognition pipeline.

use std::{collections::BTreeMap, hint::black_box, time::Instant};

use serde::Serialize;

use crate::{
    catalog::Catalog,
    dataset::Example,
    recognition::{IntentRecognizer, RecognitionOutcome, recognize},
};

const TIMING_PASSES: usize = 20;

#[derive(Default, Serialize)]
struct Counts {
    total_examples: usize,
    exact_matches: usize,
    expected_recognized: usize,
    correctly_recognized: usize,
    incorrectly_accepted: usize,
    false_accept_non_action: usize,
    opposite_intent: usize,
    incorrectly_rejected: usize,
    expected_unsupported: usize,
    unsupported_rejected: usize,
}

impl Counts {
    fn observe(&mut self, expected: &RecognitionOutcome, actual: &RecognitionOutcome) {
        let exact = expected == actual;
        let expected_action = matches!(expected, RecognitionOutcome::Recognized { .. });
        let accepted = matches!(actual, RecognitionOutcome::Recognized { .. });
        let unsupported = matches!(expected, RecognitionOutcome::Unsupported);
        self.false_accept_non_action += usize::from(accepted && !expected_action);
        self.opposite_intent += usize::from(opposite(label(expected), label(actual)));
        self.total_examples += 1;
        self.exact_matches += usize::from(exact);
        self.expected_recognized += usize::from(expected_action);
        self.correctly_recognized += usize::from(accepted && exact);
        self.incorrectly_accepted += usize::from(accepted && !exact);
        self.incorrectly_rejected += usize::from(expected_action && !accepted);
        self.expected_unsupported += usize::from(unsupported);
        self.unsupported_rejected += usize::from(unsupported && !accepted);
    }
}

fn label(outcome: &RecognitionOutcome) -> &'static str {
    use crate::intent::{Adjustment, Intent, SwitchState};
    let RecognitionOutcome::Recognized { intention } = outcome else {
        return "non_action";
    };
    match intention {
        Intent::OpenApp { .. } => "open_app",
        Intent::CloseApp { .. } => "close_app",
        Intent::Volume { adjustment } => match adjustment {
            Adjustment::Increase => "volume_up",
            Adjustment::Decrease => "volume_down",
            Adjustment::Set { .. } => "volume_set",
        },
        Intent::Brightness { adjustment } => match adjustment {
            Adjustment::Increase => "brightness_up",
            Adjustment::Decrease => "brightness_down",
            Adjustment::Set { .. } => "brightness_set",
        },
        Intent::DarkMode {
            state: SwitchState::Enable,
        } => "dark_on",
        Intent::DarkMode { .. } => "dark_off",
        Intent::Dnd {
            state: SwitchState::Enable,
        } => "dnd_on",
        Intent::Dnd { .. } => "dnd_off",
        Intent::OpenScreenshotInterface => "screenshot",
        Intent::LockScreen => "lock",
    }
}
fn opposite(a: &str, b: &str) -> bool {
    [
        ("open_app", "close_app"),
        ("volume_up", "volume_down"),
        ("brightness_up", "brightness_down"),
        ("dark_on", "dark_off"),
        ("dnd_on", "dnd_off"),
    ]
    .iter()
    .any(|&(x, y)| (a, b) == (x, y) || (a, b) == (y, x))
}

#[derive(Serialize)]
struct Mismatch<'a> {
    text: &'a str,
    category: &'a str,
    expected: &'a RecognitionOutcome,
    actual: RecognitionOutcome,
}

#[derive(Serialize)]
struct Latency {
    samples: usize,
    passes: usize,
    median_ns: u128,
    p95_ns: u128,
}

/// Aggregate and per-category scores, deviations, and in-process warm timings.
#[derive(Serialize)]
pub struct Evaluation<'a> {
    #[serde(flatten)]
    totals: Counts,
    categories: BTreeMap<&'a str, Counts>,
    by_expected_intent: BTreeMap<&'static str, Counts>,
    mismatches: Vec<Mismatch<'a>>,
    latency: Option<Latency>,
}

/// Evaluate an engine against labeled examples using the supplied catalog.
pub fn evaluate<'a>(
    engine: &dyn IntentRecognizer,
    examples: &'a [Example],
    catalog: &Catalog,
) -> Evaluation<'a> {
    let mut totals = Counts::default();
    let mut categories = BTreeMap::<_, Counts>::new();
    let mut by_expected_intent = BTreeMap::<_, Counts>::new();
    let mut mismatches = Vec::new();
    for example in examples {
        let actual = recognize(engine, &example.text, catalog);
        let expected = &example.expected;
        totals.observe(expected, &actual);
        by_expected_intent
            .entry(label(expected))
            .or_default()
            .observe(expected, &actual);
        categories
            .entry(example.category.as_str())
            .or_default()
            .observe(expected, &actual);
        if *expected != actual {
            mismatches.push(Mismatch {
                text: &example.text,
                category: &example.category,
                expected,
                actual,
            });
        }
    }

    // The scoring pass warmed the engine. Measure recognition only.
    let mut samples = Vec::new();
    for _ in 0..TIMING_PASSES {
        for example in examples {
            let start = Instant::now();
            let result = black_box(recognize(engine, black_box(&example.text), catalog));
            samples.push(start.elapsed().as_nanos());
            drop(result);
        }
    }
    samples.sort_unstable();
    let latency = (!samples.is_empty()).then(|| {
        let count = samples.len();
        Latency {
            samples: count,
            passes: TIMING_PASSES,
            median_ns: u128::midpoint(samples[(count - 1) / 2], samples[count / 2]),
            p95_ns: samples[(count * 95).div_ceil(100) - 1],
        }
    });

    Evaluation {
        totals,
        by_expected_intent,
        categories,
        mismatches,
        latency,
    }
}
