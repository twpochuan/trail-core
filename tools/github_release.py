"""Publish a complete native GitHub Release from four verified archives and their checksums."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


ASSETS = (
    "trail-aarch64-apple-darwin.tar.gz",
    "trail-x86_64-unknown-linux-gnu.tar.gz",
    "trail-aarch64-unknown-linux-gnu.tar.gz",
    "trail-x86_64-pc-windows-msvc.zip",
    "SHA256SUMS",
)


def api(route, *args):
    endpoint = f"repos/{os.environ['GH_REPO']}/{route}"
    return json.loads(subprocess.check_output(["gh", "api", endpoint, *args]))


def tag_target(tag):
    ref = f"refs/tags/{tag}"
    for item in api(f"git/matching-refs/tags/{tag}"):
        if item["ref"] == ref:
            obj = item["object"]
            while obj["type"] == "tag":
                obj = api(f"git/tags/{obj['sha']}")["object"]
            return obj["sha"]
    return None


def existing_release(tag):
    # The list includes drafts for a writer and never mistakes an API error for absence.
    endpoint = f"repos/{os.environ['GH_REPO']}/releases?per_page=100"
    query = f".[] | select(.tag_name == {json.dumps(tag)}) | .id"
    ids = subprocess.check_output(["gh", "api", endpoint, "--paginate", "--jq", query], text=True).split()
    if len(ids) > 1:
        raise SystemExit(f"Ambiguous release for {tag}")
    return api(f"releases/{ids[0]}") if ids else None


def asset_digests(release):
    return {asset["name"]: asset.get("digest") if asset["state"] == "uploaded" else None
            for asset in release["assets"]}


def publish(tag, commit, folder):
    if not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag):
        raise SystemExit("Expected a stable release tag such as v1.2.3")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("Expected a full GitHub source commit")
    expected = {name: "sha256:" + hashlib.sha256((folder / name).read_bytes()).hexdigest()
                for name in ASSETS}
    checksums = "".join(f"{expected[name][7:]}  {name}\n" for name in ASSETS if name != "SHA256SUMS")
    if (folder / "SHA256SUMS").read_bytes() != checksums.encode("ascii"):
        raise SystemExit("SHA256SUMS must identify all four verified archives")
    notes = f"Native trail binaries built from `{commit}` by the native release workflow."
    existing_tag = tag_target(tag)
    if existing_tag is not None and existing_tag != commit:
        raise SystemExit(f"Tag {tag} already points to a different object")
    release = existing_release(tag)
    if release is None:
        if existing_tag is not None:
            raise SystemExit(f"An existing tag {tag} has no matching release")
        release = api("releases", "--method", "POST", "-f", f"tag_name={tag}", "-f",
                      f"target_commitish={commit}", "-f", f"name={tag}", "-f", f"body={notes}",
                      "-F", "draft=true")
    if release["target_commitish"] != commit or release["body"] != notes or release["prerelease"]:
        raise SystemExit(f"Release {tag} belongs to a different publication")
    current = asset_digests(release)
    if not release["draft"]:
        if existing_tag != commit or current != expected:
            raise SystemExit(f"Published release {tag} differs from this candidate")
        print(release["html_url"])
        return
    if current.keys() - expected.keys():
        raise SystemExit(f"Draft {tag} contains unexpected assets")
    changed = [folder / name for name in ASSETS if current.get(name) != expected[name]]
    if changed:
        subprocess.run(["gh", "release", "upload", tag, *changed, "--clobber"], check=True)
    route = f"releases/{release['id']}"
    if asset_digests(api(route)) != expected:
        raise SystemExit("Draft assets differ from the verified archives and checksums")
    target = tag_target(tag)
    if target is None:
        api("git/refs", "--method", "POST", "-f", f"ref=refs/tags/{tag}", "-f", f"sha={commit}")
    elif target != commit:
        raise SystemExit(f"Tag {tag} changed during publication")
    result = api(route, "--method", "PATCH", "-F", "draft=false")
    print(result["html_url"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("commit")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    publish(args.tag, args.commit, args.directory)
