"""Print the stable release version for a selected commit without reserving a tag."""
import argparse
import json
import os
import re
import subprocess
import tomllib


NUMBER = r"(0|[1-9][0-9]*)"
STABLE_TAG = re.compile(rf"v{NUMBER}\.{NUMBER}\.{NUMBER}")


def output(*args):
    return subprocess.check_output(args, text=True).strip()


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
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.source):
        parser.error("Supply the full source commit ID")
    repo = os.environ["GH_REPO"]
    pages = json.loads(output("gh", "api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"))
    releases = [release for page in pages for release in page]
    try:
        version = release_version(args.source, args.bump, releases)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(version)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print(f"version={version}", file=out)


if __name__ == "__main__":
    main()
