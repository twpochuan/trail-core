use crate::git::{GitError, GitReader, Observation};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use trail_model::GitAnchor;
use trail_store::BriefFacts;

#[derive(Default, Serialize)]
pub(crate) struct BriefReport {
    heads: Vec<Value>,
    reviews: Vec<Value>,
    evidence: Vec<Value>,
    unresolved: Vec<Value>,
}

/// A single immutable comparison. Only paths with compatible pins require Git I/O.
pub(crate) struct Observations<'a> {
    repo: &'a str,
    format: &'a str,
    path: Option<&'a str>,
    commit: Option<String>,
    entries: BTreeMap<&'a str, Observation>,
}

impl Observations<'_> {
    fn matches(&self, pin: &GitAnchor) -> bool {
        pin.target.repo == self.repo && self.path.is_none_or(|p| pin.target.path == p)
    }

    fn compare(&self, pin: &GitAnchor) -> (Option<&str>, Value) {
        if pin.at.object_format != self.format {
            return (None, json!({"status":"object_format_mismatch"}));
        }
        let Some(commit) = &self.commit else {
            return (None, json!({"status":"commit_unavailable"}));
        };
        let result = match &self.entries[pin.target.path.as_str()] {
            Observation::File(blob) => json!({
                "status": if *blob == pin.at.blob { "file_unchanged" } else { "file_changed" }
            }),
            Observation::Status(status) => status.clone(),
        };
        (Some(commit), result)
    }
}

pub(crate) fn observe<'a>(
    facts: &'a BriefFacts,
    git: &'a GitReader,
    selector: &str,
    path: Option<&'a str>,
) -> Result<Observations<'a>, GitError> {
    let mut view = Observations {
        repo: git.id(),
        format: git.format(),
        path,
        commit: None,
        entries: BTreeMap::new(),
    };
    let paths: BTreeSet<_> = facts
        .anchors
        .values()
        .flatten()
        .filter(|pin| view.matches(pin) && pin.at.object_format == view.format)
        .map(|pin| pin.target.path.as_str())
        .collect();
    if !paths.is_empty() {
        view.commit = git.resolve(selector)?;
        if let Some(commit) = &view.commit {
            for path in paths {
                view.entries.insert(path, git.observe(commit, path)?);
            }
        }
    }
    Ok(view)
}

/// Assembly consumes a closed store snapshot and makes no further Git calls.
pub(crate) fn assemble(facts: &BriefFacts, view: &Observations<'_>) -> BriefReport {
    let mut report = BriefReport::default();
    for group in &facts.heads {
        let head = &group.head;
        let before = report.evidence.len();
        let mut seen = BTreeSet::new();
        for source in std::iter::once(head).chain(&group.citations) {
            for pin in &facts.anchors[&source.revision_id] {
                if !view.matches(pin) || !seen.insert((source, pin)) {
                    continue;
                }
                let (commit, result) = view.compare(pin);
                report.evidence.push(json!({
                    "reporting_head":head, "evidence":source,
                    "target":pin.target, "at":pin.at, "comparison_commit":commit, "result":result
                }));
            }
        }
        if view.path.is_some() && report.evidence.len() == before {
            continue;
        }
        if view.path.is_none() {
            for missing in &group.unresolved {
                report
                    .unresolved
                    .push(json!({"reporting_head":head,"evidence":missing}));
            }
        }
        report.heads.push(json!(head));
        for review in &group.reviews {
            report.reviews.push(json!({
                "reporting_head":head,"coordinate":review.coordinate,
                "author":review.author, "verb":review.verb, "to":head,"text":review.text
            }));
        }
    }
    report
}
