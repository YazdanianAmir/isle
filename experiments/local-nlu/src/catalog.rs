// SPDX-License-Identifier: GPL-3.0-or-later

use std::{collections::HashSet, io::Read};

use serde::Deserialize;

use crate::intent::ApplicationTarget;

/// A mock catalog entry. Aliases and running status are local to this catalog.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Application {
    pub display_name: String,
    pub desktop_id: String,
    #[serde(default)]
    pub aliases: Vec<String>,
    #[serde(default)]
    pub running: bool,
}

/// Exact name, ID and alias lookup over a supplied set of apps.
#[derive(Debug)]
pub struct Catalog {
    apps: Vec<Application>,
}

pub(crate) enum Resolution<'a> {
    Unique(&'a Application),
    Ambiguous(Vec<ApplicationTarget>),
    Unknown,
    NotRunning,
}

impl Application {
    pub(crate) fn target(&self) -> ApplicationTarget {
        ApplicationTarget {
            display_name: self.display_name.clone(),
            desktop_id: self.desktop_id.clone(),
        }
    }
}

impl Catalog {
    #[cfg(feature = "semantic")]
    pub(crate) fn names(&self) -> impl Iterator<Item = String> {
        self.apps
            .iter()
            .flat_map(|app| {
                app.aliases
                    .iter()
                    .chain([&app.display_name, &app.desktop_id])
            })
            .map(|s| normalize(s))
    }
    /// Read a JSON array and validate its names and desktop identifiers.
    pub fn from_reader(reader: impl Read) -> Result<Self, String> {
        let apps = serde_json::from_reader(reader).map_err(|err| err.to_string())?;
        Self::new(apps)
    }

    /// Require nonempty names, well-formed IDs and unique normalized IDs.
    /// Duplicate names and aliases are allowed and can produce ambiguity.
    pub fn new(apps: Vec<Application>) -> Result<Self, String> {
        let mut ids = HashSet::new();
        for app in &apps {
            if app.display_name.trim().is_empty()
                || app.aliases.iter().any(|alias| alias.trim().is_empty())
            {
                return Err("application display names and aliases must be nonempty".into());
            }
            // Permit desktop filename characters, with no path or whitespace.
            let valid_id = app.desktop_id.strip_suffix(".desktop").is_some_and(|stem| {
                !stem.is_empty()
                    && stem
                        .chars()
                        .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '.' | '_' | '-'))
            });
            if !valid_id {
                return Err(format!("invalid desktop ID {:?}", app.desktop_id));
            }
            if !ids.insert(normalize(&app.desktop_id)) {
                return Err(format!("duplicate desktop ID {:?}", app.desktop_id));
            }
        }
        Ok(Self { apps })
    }

    pub(crate) fn contains_target(&self, target: &ApplicationTarget, running: bool) -> bool {
        self.apps.iter().any(|app| {
            app.desktop_id == target.desktop_id
                && app.display_name == target.display_name
                && (!running || app.running)
        })
    }

    pub(crate) fn resolve(&self, text: &str, running_only: bool) -> Resolution<'_> {
        let key = normalize(text);
        let by_id = self
            .apps
            .iter()
            .find(|app| normalize(&app.desktop_id) == key);
        let matches = |app: &&Application| {
            normalize(&app.display_name) == key
                || app.aliases.iter().any(|alias| normalize(alias) == key)
        };
        let mut named = match by_id {
            Some(app) => vec![app],
            None => self.apps.iter().filter(matches).collect(),
        };
        if named.is_empty() {
            return Resolution::Unknown;
        }
        if running_only {
            named.retain(|app| app.running);
        }
        match named.as_slice() {
            [] => Resolution::NotRunning,
            [app] => Resolution::Unique(app),
            _ => {
                let mut candidates: Vec<_> = named.iter().map(|app| app.target()).collect();
                candidates.sort_by(|a, b| a.desktop_id.cmp(&b.desktop_id));
                Resolution::Ambiguous(candidates)
            }
        }
    }
}

fn normalize(text: &str) -> String {
    text.split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase()
}

#[cfg(test)]
mod tests {
    use super::Catalog;

    #[test]
    fn catalog_rejects_invalid_or_duplicate_ids() {
        for data in [
            r#"[{"display_name":"A","desktop_id":"../a.desktop"}]"#,
            r#"[{"display_name":"A","desktop_id":"A.desktop"},{"display_name":"B","desktop_id":"a.desktop"}]"#,
            r#"[{"display_name":" ","desktop_id":"a.desktop"}]"#,
            r#"[{"display_name":"A","desktop_id":"a.desktop","aliases":[""]}]"#,
        ] {
            assert!(Catalog::from_reader(data.as_bytes()).is_err(), "{data}");
        }
    }
}
