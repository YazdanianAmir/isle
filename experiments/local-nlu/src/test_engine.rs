// SPDX-License-Identifier: GPL-3.0-or-later

//! A fixture command syntax for exercising the framework alongside the natural-language grammar.

use crate::{
    intent::SwitchState,
    recognition::{Candidate, IntentRecognizer, Proposal, ProposedAdjustment},
};

/// Accepts explicitly documented test commands with free-form parameter slots.
pub struct TestEngine;

impl IntentRecognizer for TestEngine {
    fn propose<'a>(&self, text: &'a str) -> Proposal<'a> {
        let (command, argument) = head_and_rest(text);
        let candidate = match command.to_ascii_lowercase().as_str() {
            "open" => Candidate::OpenApp(argument),
            "close" => Candidate::CloseApp(argument),
            "volume" => match adjustment(argument) {
                Some(adjustment) => Candidate::Volume(adjustment),
                None => return Proposal::NoMatch,
            },
            "brightness" => match adjustment(argument) {
                Some(adjustment) => Candidate::Brightness(adjustment),
                None => return Proposal::NoMatch,
            },
            "dark_mode" => match switch(argument) {
                Some(state) => Candidate::DarkMode(state),
                None => return Proposal::NoMatch,
            },
            "dnd" => match switch(argument) {
                Some(state) => Candidate::Dnd(state),
                None => return Proposal::NoMatch,
            },
            "screenshot" if argument.is_empty() => Candidate::OpenScreenshotInterface,
            "lock" if argument.is_empty() => Candidate::LockScreen,
            _ => return Proposal::NoMatch,
        };
        Proposal::Candidate(candidate)
    }
}

fn head_and_rest(text: &str) -> (&str, &str) {
    let text = text.trim();
    text.split_once(char::is_whitespace)
        .map_or((text, ""), |(head, rest)| (head, rest.trim_start()))
}

fn adjustment(argument: &str) -> Option<ProposedAdjustment<'_>> {
    let (command, level) = head_and_rest(argument);
    match command.to_ascii_lowercase().as_str() {
        "" | "set" => Some(ProposedAdjustment::Set(level)),
        "up" if level.is_empty() => Some(ProposedAdjustment::Increase),
        "down" if level.is_empty() => Some(ProposedAdjustment::Decrease),
        _ => None,
    }
}

fn switch(argument: &str) -> Option<Option<SwitchState>> {
    match argument.to_ascii_lowercase().as_str() {
        "" => Some(None),
        "on" => Some(Some(SwitchState::Enable)),
        "off" => Some(Some(SwitchState::Disable)),
        _ => None,
    }
}
