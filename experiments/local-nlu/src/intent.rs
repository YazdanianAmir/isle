// SPDX-License-Identifier: GPL-3.0-or-later

use serde::{Deserialize, Serialize};

/// The catalog identity of an application selected by entity resolution.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ApplicationTarget {
    pub display_name: String,
    pub desktop_id: String,
}

/// A finite requested level in the inclusive range 0–100.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(try_from = "f64")]
pub struct Percent(f64);

impl Percent {
    /// Return the original requested percent level.
    pub fn get(self) -> f64 {
        self.0
    }
}

impl TryFrom<f64> for Percent {
    type Error = &'static str;

    fn try_from(value: f64) -> Result<Self, Self::Error> {
        if (0.0..=100.0).contains(&value) {
            Ok(Self(value))
        } else {
            Err("level must be between 0 and 100")
        }
    }
}

/// An absolute setting or one relative step in the specified direction.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Adjustment {
    Set { level: Percent },
    Increase,
    Decrease,
}

/// Boolean settings always carry an explicit direction.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SwitchState {
    Enable,
    Disable,
}

/// The eight experimental action families with resolved, typed parameters.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "intent", rename_all = "snake_case", deny_unknown_fields)]
pub enum Intent {
    OpenApp {
        application: ApplicationTarget,
    },
    CloseApp {
        application: ApplicationTarget,
    },
    Volume {
        adjustment: Adjustment,
    },
    Brightness {
        adjustment: Adjustment,
    },
    DarkMode {
        state: SwitchState,
    },
    Dnd {
        state: SwitchState,
    },
    /// Open the screenshot interface. The user chooses whether to capture.
    OpenScreenshotInterface,
    LockScreen,
}
