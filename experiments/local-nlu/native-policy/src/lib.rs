// SPDX-License-Identifier: GPL-3.0-or-later
//! Shared M13 policy API. The historical worker remains a standalone executable.
#[allow(dead_code)]
#[path = "main.rs"]
mod worker;
pub use worker::RuntimePolicy;
