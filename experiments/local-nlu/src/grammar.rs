// SPDX-License-Identifier: GPL-3.0-or-later

//! Small English grammar with bounded matching and borrowed parameter spans.

use crate::{
    intent::SwitchState::{self, Disable, Enable},
    recognition::{Candidate, IntentRecognizer, Proposal, ProposedAdjustment},
};

const MAX_BYTES: usize = 512;
const MAX_TOKENS: usize = 48;

/// Deterministic, whole-utterance English recognizer for the experimental domain.
pub struct GrammarRecognizer;

impl IntentRecognizer for GrammarRecognizer {
    fn propose<'a>(&self, text: &'a str) -> Proposal<'a> {
        let text = text.trim();
        if text.len() > MAX_BYTES {
            return Proposal::NoMatch;
        }

        let mut matches = Vec::new();
        let sentence = text
            .strip_suffix(['.', '?', '!'])
            .unwrap_or(text)
            .trim_end();
        collect_matches(sentence, false, &mut matches);
        if sentence != text {
            // Sentence punctuation can also be part of a cataloged app name.
            collect_matches(text, true, &mut matches);
        }
        match matches.as_slice() {
            [] => Proposal::NoMatch,
            [candidate] => Proposal::Candidate(*candidate),
            _ => Proposal::Matches(matches),
        }
    }
}

fn collect_matches<'a>(text: &'a str, apps_only: bool, matches: &mut Vec<Candidate<'a>>) {
    let words: Vec<_> = text.split_whitespace().take(MAX_TOKENS + 1).collect();
    if words.is_empty() || words.len() > MAX_TOKENS {
        return;
    }

    for start in matching_ends(&words, POLITE_PREFIX, true, false) {
        for suffix in POLITE_SUFFIX {
            let Some(end) = words.len().checked_sub(suffix.split_whitespace().count()) else {
                continue;
            };
            if start >= end || phrase_len(&words[end..], suffix, true, false).is_none() {
                continue;
            }
            let command = &words[start..end];
            let before_suffix = !suffix.is_empty();
            for &(form, pattern) in RULES {
                if apps_only && !form.application() {
                    continue;
                }
                for end in matching_ends(command, pattern, false, before_suffix) {
                    let rest = &command[end..];
                    let capture = span(text, rest);
                    let body = if before_suffix {
                        capture.strip_suffix(',').unwrap_or(capture).trim_end()
                    } else {
                        capture
                    };
                    for candidate in [
                        form.candidate(body),
                        (form.application() && body != capture)
                            .then(|| form.candidate(capture))
                            .flatten(),
                    ]
                    .into_iter()
                    .flatten()
                    {
                        if !matches.contains(&candidate) {
                            matches.push(candidate);
                        }
                    }
                }
            }
        }
    }
}

/// Each fragment is a list of phrases. An empty phrase makes it optional.
type Fragment = &'static [&'static str];

fn matching_ends(
    words: &[&str],
    fragments: &[Fragment],
    wrapper: bool,
    final_comma: bool,
) -> Vec<usize> {
    // One state per token position. Equivalent paths merge after each fragment.
    let mut positions = vec![0];
    for fragment in fragments {
        let mut next = Vec::new();
        for start in positions {
            for phrase in *fragment {
                if let Some(len) = phrase_len(&words[start..], phrase, wrapper, final_comma) {
                    let end = start + len;
                    if !next.contains(&end) {
                        next.push(end);
                    }
                }
            }
        }
        positions = next;
        if positions.is_empty() {
            break;
        }
    }
    positions
}

fn phrase_len(words: &[&str], phrase: &str, wrapper: bool, final_comma: bool) -> Option<usize> {
    let mut len = 0;
    for expected in phrase.split_whitespace() {
        let mut word = *words.get(len)?;
        len += 1;
        if wrapper || (final_comma && len == words.len()) {
            word = word.strip_suffix(',').unwrap_or(word);
        }
        if !word.eq_ignore_ascii_case(expected) {
            return None;
        }
    }
    Some(len)
}

fn span<'a>(text: &'a str, words: &[&str]) -> &'a str {
    let (Some(first), Some(last)) = (words.first(), words.last()) else {
        return "";
    };
    // The tokens are slices from split_whitespace on this same text.
    let base = text.as_ptr() as usize;
    let start = first.as_ptr() as usize - base;
    let end = last.as_ptr() as usize - base + last.len();
    &text[start..end]
}

#[derive(Clone, Copy)]
enum Form {
    Open,
    Close,
    VolumeSet,
    VolumeUp,
    VolumeDown,
    BrightnessSet,
    BrightnessUp,
    BrightnessDown,
    DarkMode(Option<SwitchState>),
    Dnd(Option<SwitchState>),
    Screenshot,
    Lock,
}

impl Form {
    fn application(self) -> bool {
        matches!(self, Self::Open | Self::Close)
    }

    fn candidate(self, slot: &str) -> Option<Candidate<'_>> {
        use ProposedAdjustment::{Decrease, Increase, Set};
        let candidate = match self {
            Self::Open => Candidate::OpenApp(slot),
            Self::Close => Candidate::CloseApp(slot),
            Self::VolumeSet => Candidate::Volume(Set(slot)),
            Self::BrightnessSet => Candidate::Brightness(Set(slot)),
            _ if !slot.is_empty() => return None,
            Self::VolumeUp => Candidate::Volume(Increase),
            Self::VolumeDown => Candidate::Volume(Decrease),
            Self::BrightnessUp => Candidate::Brightness(Increase),
            Self::BrightnessDown => Candidate::Brightness(Decrease),
            Self::DarkMode(state) => Candidate::DarkMode(state),
            Self::Dnd(state) => Candidate::Dnd(state),
            Self::Screenshot => Candidate::OpenScreenshotInterface,
            Self::Lock => Candidate::LockScreen,
        };
        Some(candidate)
    }
}

const POLITE_PREFIX: &[Fragment] = &[
    &["", "can you", "could you", "would you", "will you"],
    &["", "please"],
];
const POLITE_SUFFIX: Fragment = &["", "please", "for me", "for me please"];
const THE: Fragment = &["", "the"];
const VOLUME: Fragment = &["volume", "sound", "audio"];
const BRIGHTNESS: Fragment = &["brightness", "screen brightness", "display brightness"];
const SCREEN: Fragment = &["screen", "display"];
const ADJUST: Fragment = &["set", "change", "adjust"];
const RAISE: Fragment = &["increase", "raise"];
const LOWER: Fragment = &["decrease", "lower", "reduce"];
const DARK: Fragment = &["dark mode", "dark theme"];
const QUIET: Fragment = &["do not disturb", "dnd"];

// Each row is a sequence of fragments. App and absolute-level forms bind the
// remaining text to the named slot for that form. Other forms require no remainder.
const RULES: &[(Form, &[Fragment])] = &[
    (Form::Open, &[&["open", "launch", "start", "bring up"], THE]),
    (Form::Close, &[&["close", "quit", "exit"], THE]),
    (Form::VolumeSet, &[ADJUST, THE, VOLUME, &["to", "at"]]),
    (
        Form::VolumeSet,
        &[&["turn"], THE, VOLUME, &["up", "down"], &["to"]],
    ),
    (
        Form::VolumeSet,
        &[&["turn"], &["up", "down"], THE, VOLUME, &["to"]],
    ),
    (Form::VolumeUp, &[RAISE, THE, VOLUME]),
    (Form::VolumeDown, &[LOWER, THE, VOLUME]),
    (Form::VolumeUp, &[&["turn"], THE, VOLUME, &["up"]]),
    (Form::VolumeDown, &[&["turn"], THE, VOLUME, &["down"]]),
    (Form::VolumeUp, &[&["turn up"], THE, VOLUME]),
    (Form::VolumeDown, &[&["turn down"], THE, VOLUME]),
    (Form::VolumeUp, &[&["make"], THE, VOLUME, &["louder"]]),
    (
        Form::VolumeDown,
        &[&["make"], THE, VOLUME, &["quieter", "softer"]],
    ),
    (
        Form::BrightnessSet,
        &[ADJUST, THE, BRIGHTNESS, &["to", "at"]],
    ),
    (
        Form::BrightnessSet,
        &[&["turn"], THE, BRIGHTNESS, &["up", "down"], &["to"]],
    ),
    (Form::BrightnessUp, &[RAISE, THE, BRIGHTNESS]),
    (Form::BrightnessDown, &[LOWER, THE, BRIGHTNESS]),
    (Form::BrightnessUp, &[&["turn"], THE, BRIGHTNESS, &["up"]]),
    (
        Form::BrightnessDown,
        &[&["turn"], THE, BRIGHTNESS, &["down"]],
    ),
    (Form::BrightnessUp, &[&["make"], THE, SCREEN, &["brighter"]]),
    (
        Form::BrightnessDown,
        &[&["make"], THE, SCREEN, &["darker", "dimmer"]],
    ),
    (
        Form::DarkMode(Some(Enable)),
        &[&["enable", "activate", "switch to", "turn on"], THE, DARK],
    ),
    (
        Form::DarkMode(Some(Disable)),
        &[&["disable", "deactivate", "turn off"], THE, DARK],
    ),
    (
        Form::DarkMode(Some(Enable)),
        &[&["turn", "switch"], THE, DARK, &["on"]],
    ),
    (
        Form::DarkMode(Some(Disable)),
        &[&["turn", "switch"], THE, DARK, &["off"]],
    ),
    (
        Form::DarkMode(Some(Disable)),
        &[&["switch to"], THE, &["light mode", "light theme"]],
    ),
    (Form::DarkMode(None), &[&["turn", "switch"], THE, DARK]),
    (
        Form::Dnd(Some(Enable)),
        &[&["enable", "activate", "turn on"], THE, QUIET],
    ),
    (
        Form::Dnd(Some(Disable)),
        &[&["disable", "deactivate", "turn off"], THE, QUIET],
    ),
    (
        Form::Dnd(Some(Enable)),
        &[&["turn", "switch"], THE, QUIET, &["on"]],
    ),
    (
        Form::Dnd(Some(Disable)),
        &[&["turn", "switch"], THE, QUIET, &["off"]],
    ),
    (Form::Dnd(None), &[&["turn", "switch"], THE, QUIET]),
    (Form::Screenshot, &[&["take"], &["", "a"], &["screenshot"]]),
    (
        Form::Screenshot,
        &[
            &["open", "show"],
            THE,
            &["screenshot tool", "screenshot interface"],
        ],
    ),
    (
        Form::Lock,
        &[
            &["lock"],
            &["", "the", "my", "this"],
            &["screen", "computer", "session"],
        ],
    ),
];
