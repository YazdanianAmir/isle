// SPDX-License-Identifier: GPL-3.0-or-later

//! Text recognition experiment with a pure validation boundary and no desktop executor.

pub mod catalog;
pub mod dataset;
pub mod decision;
pub mod evaluation;
pub mod grammar;
pub mod intent;
pub mod number;
pub mod recognition;
#[cfg(feature = "semantic")]
pub mod semantic;
pub mod test_engine;
mod validation;
