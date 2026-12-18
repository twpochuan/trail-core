"""Print the stable release version for a selected commit without reserving a tag."""
import argparse
import json
import os
import re
import subprocess
import tomllib


NUMBER = r"(0|[1-9][0-9]*)"
STABLE_TAG = re.compile(rf"v{NUMBER}\.{NUMBER}\.{NUMBER}")
# The six protected check names also identify eligible historical runs.
FOUNDATION_JOBS = (
    "Quality", "CrateLens",
    "Native tests (aarch64-apple-darwin)", "Native tests (x86_64-unknown-linux-gnu)",
    "Native tests (aarch64-unknown-linux-gnu)", "Native tests (x86_64-pc-windows-msvc)",
)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def require_foundation(repo, source):
    actions = f"repos/{repo}/actions"
    # Filtering for success could hide a newer failed or unfinished run.
    runs = json.loads(output("gh", "api", f"{actions}/workflows/foundation.yml/runs"
                             f"?branch=main&event=push&head_sha={source}&per_page=1"))["workflow_runs"]
    run = runs[0] if runs else {}
    run_id, attempt = run.get("id"), run.get("run_attempt")
    if (run.get("event") != "push" or run.get("head_branch") != "main" or run.get("head_sha") != source
            or run.get("status") != "completed" or run.get("conclusion") != "success"
            or any(type(n) is not int or n < 1 for n in (run_id, attempt))):
        raise ValueError("The selected commit needs a successful Foundation push run on main.")

    # A docs-only run can succeed with skipped jobs. Never combine partial retries.
    page = json.loads(output("gh", "api", f"{actions}/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"))
    jobs = page["jobs"]
    if len(jobs) != page["total_count"]:
        raise ValueError("Incomplete Foundation job list.")
    for name in FOUNDATION_JOBS:
        matches = [job for job in jobs if job["name"] == name]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one {name} job in Foundation run {run_id}, attempt {attempt}.")
        job = matches[0]
        if (job.get("run_id") != run_id or job.get("run_attempt") != attempt
                or job.get("head_sha") != source or job.get("conclusion") != "success"):
            raise ValueError(f"{name} must pass in Foundation run {run_id}, attempt {attempt}.")


def release_version(source, bump, releases):
    stable = {}
    for release in releases:
        tag = release["tag_name"]
        match = STABLE_TAG.fullmatch(tag)
        if match and not release["draft"] and not release["prerelease"]:
            stable[tuple(map(int, match.groups()))] = tag

    for numbers in sorted(stable, reverse=True):
        tag = stable[numbers]
        commit = output("git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
        if commit == source:
            return tag

    if stable:
        major, minor, patch = max(stable)
        latest = stable[major, minor, patch]
        if subprocess.run(["git", "merge-base", "--is-ancestor", f"refs/tags/{latest}", source]).returncode:
            raise ValueError(f"The selected commit must descend from the latest stable release {latest}")
        if bump == "major":
            major, minor, patch = major + 1, 0, 0
        elif bump == "minor":
            minor, patch = minor + 1, 0
        else:
            patch += 1
        version = f"v{major}.{minor}.{patch}"
    else:
        manifest = tomllib.loads(output("git", "show", f"{source}:Cargo.toml"))
        version = "v" + manifest["package"]["version"]
        if not STABLE_TAG.fullmatch(version):
            raise ValueError("The first release requires a stable version in the root Cargo.toml")

    matching = next((release for release in releases if release["tag_name"] == version), None)
    if matching and not (matching["draft"] and not matching["prerelease"]
                         and matching["target_commitish"] == source):
        raise ValueError(f"A different release already uses {version}")
    if output("git", "tag", "--list", version):
        pinned = output("git", "rev-parse", "--verify", f"refs/tags/{version}^{{commit}}")
        # A read-only token can miss a draft. The publisher checks ownership
        # before resuming it and rejects an orphan tag.
        if pinned != source:
            raise ValueError(f"The existing tag {version} cannot be used for this release")
    return version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Full source commit ID")
    parser.add_argument("bump", choices=("patch", "minor", "major"))
    parser.add_argument("--require-foundation", action="store_true",
                        help="Check all six Foundation jobs when previewing a version locally")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.source):
        parser.error("Supply the full source commit ID")
    repo = os.environ["GH_REPO"]
    # Only a verified source may reach the packaging jobs, even if the caller omits the flag.
    github_output = os.environ.get("GITHUB_OUTPUT")
    try:
        if github_output is not None or args.require_foundation:
            require_foundation(repo, args.source)
        pages = json.loads(output("gh", "api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"))
        releases = [release for page in pages for release in page]
        version = release_version(args.source, args.bump, releases)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(version)
    if github_output is not None:
        with open(github_output, "a", encoding="utf-8") as out:
            print(f"source_commit={args.source}", file=out)
            print(f"version={version}", file=out)


if __name__ == "__main__":
    main()
