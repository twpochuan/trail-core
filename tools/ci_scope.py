"""Select the documentation shortcut only for a verified Foundation comparison."""
import os
import re
import subprocess


def git(*args):
    return subprocess.check_output(["git", *args])


def ordinary_name(name):
    # Let native hosts try unusual new names, including Windows device names.
    stem = name.partition(b".")[0].rstrip().lower()
    return (re.fullmatch(rb"[a-zA-Z0-9._ -]+", name) is not None and not name.endswith((b".", b" "))
            and not re.fullmatch(rb"con|prn|aux|nul|com[0-9]|lpt[0-9]", stem))


def docs_only():
    event = os.environ.get("GITHUB_EVENT_NAME")
    base = os.environ.get("BASE", "")
    submitted = os.environ.get("SUBMITTED", "")
    head, *parents = git("show", "-s", "--format=%H %P", "HEAD").decode("ascii").split()
    if head != os.environ.get("GITHUB_SHA") or head == base or not re.fullmatch("[0-9a-f]{40}", base):
        return False
    if event == "pull_request":
        if parents != [base, submitted]:
            return False
    elif event == "push" and not submitted:
        git("merge-base", "--is-ancestor", base, head)
    else:
        return False

    # Inspect both sides of moves, including mode changes. Keep paths as NUL-delimited bytes.
    options = ("-z", "--no-renames", "--ignore-submodules=none", base, head, "--")
    raw = git("diff", "--raw", *options)
    if not raw.endswith(b"\0"):
        return False
    fields = raw[:-1].split(b"\0")
    for header, path in zip(fields[::2], fields[1::2], strict=True):
        old, new, _, _, status = header.removeprefix(b":").split()
        if {old, new} - {b"000000", b"100644"} or status not in (b"A", b"D", b"M"):
            return False
        if path in (b"README.md", b"ROADMAP.md", b"AGENTS.md"):
            continue
        # The published examples in the M1 contract are CLI test inputs.
        if path.lower() == b"docs/m1-contract.md" or not (path.startswith(b"docs/") and path.endswith(b".md")):
            return False
        if status == b"A":
            # Leave room for the Windows checkout root. Native hosts decide if a longer path works.
            if len(path) > 200 or not all(ordinary_name(name) for name in path.split(b"/")):
                return False

    # A case-insensitive checkout can lose a file or conflate a directory with a file.
    paths = git("ls-tree", "-rtz", "--name-only", head, "--", "docs").lower().split(b"\0")
    if len(paths) != len(set(paths)):
        return False

    # Binary changes have no line counts, even if the path ends in .md.
    stats = git("diff", "--numstat", *options)
    return bool(stats) and not any(row.startswith(b"-\t-\t") for row in stats.split(b"\0"))


if __name__ == "__main__":
    try:
        result = docs_only()
    except (OSError, subprocess.CalledProcessError, ValueError):
        result = False
    print("docs_only=true" if result else "docs_only=false")
