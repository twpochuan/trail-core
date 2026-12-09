use crate::git::{GitError, GitReader};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;

/// Facts visible at a single store cut, compared with one immutable Git commit.
#[derive(Default, Serialize)]
pub(crate) struct BriefReport {
    heads: Vec<Value>,
    reviews: Vec<Value>,
    evidence: Vec<Value>,
    unresolved: Vec<Value>,
}

fn items(value: &Value) -> impl Iterator<Item = &Value> {
    value.as_array().into_iter().flatten()
}

pub(crate) fn assemble(
    facts: &Value,
    git: &GitReader,
    selector: &str,
    path: Option<&str>,
) -> Result<BriefReport, GitError> {
    let mut report = BriefReport::default();
    // The outer option records whether resolution was attempted. A missing
    // selector is itself a stable observation for all matching-format pins.
    let mut selection = None;
    for group in items(facts) {
        let head = &group["head"];
        let head_coord = &head["coordinate"];
        let before = report.evidence.len();
        let mut seen = BTreeSet::new();
        for record in std::iter::once(head).chain(items(&group["citations"])) {
            let coordinate = &record["coordinate"];
            if record["body"].is_null() {
                if path.is_none() {
                    report
                        .unresolved
                        .push(json!({"reporting_head":head_coord,"evidence":coordinate}));
                }
                continue;
            }
            for anchor in items(&record["body"]["annotations"]["core/anchors"]) {
                let target = &anchor["target"];
                if target["scheme"] != "git-path"
                    || target["repo"] != git.id()
                    || path.is_some_and(|p| target["path"] != p)
                    || !seen.insert((
                        coordinate.to_string(),
                        target.to_string(),
                        anchor["at"].to_string(),
                    ))
                {
                    continue;
                }
                let comparison = if anchor["at"]["object_format"] == git.format() {
                    if selection.is_none() {
                        selection = Some(git.resolve(selector)?);
                    }
                    selection.as_ref().and_then(Option::as_deref)
                } else {
                    None
                };
                let result = git.compare(anchor, comparison)?;
                report.evidence.push(json!({
                    "reporting_head":head_coord, "evidence":coordinate,
                    "target":target,"at":anchor["at"], "comparison_commit":comparison, "result":result
                }));
            }
        }
        if path.is_some() && report.evidence.len() == before {
            continue;
        }
        report.heads.push(head_coord.clone());
        for review in items(&group["reviews"]) {
            report.reviews.push(json!({
                "reporting_head":head_coord,"coordinate":review["coordinate"],
                "author":review["body"]["origin"], "verb":review["verb"],
                "to":head_coord,"text":review["body"]["text"]
            }));
        }
    }
    Ok(report)
}
