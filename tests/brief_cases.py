"""Exercise the production handoff and compare an independent reader at the same cut."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from git_environment import isolate_git
from handoff_compare import assert_same
from native_cases import finish

ROOT = Path(__file__).resolve().parents[1]
REPO_ID = "950a962c-3b32-4c48-acd3-56e450c1440a"
GUIDE = "docs/guide.txt"
OTHER = "docs/check.txt"
ORIGINAL = b"First line.\r\nReview this line.\r\nFinal line without LF"
PASSAGE = b"Review this line.\r\nFinal line without LF"


def run(argv, *, data=None, cwd=None):
    proc = subprocess.run(argv, input=data, capture_output=True, cwd=cwd)
    if proc.returncode:
        raise AssertionError((argv, proc.returncode, proc.stdout, proc.stderr))
    return proc.stdout


def at_coordinate(coord):
    return [coord["origin_store_id"], coord["object_ulid"], "--rev", coord["revision_id"]]


class Case:
    def __init__(self, root, binary, git):
        self.root = root
        self.repo = root / "repository"
        self.repo.mkdir()
        self.binary = binary
        self.git_exe = git
        self.store = root / "sender"
        self.git("init", "-q")
        self.git("config", "user.name", "Trail reader")
        self.git("config", "user.email", "reader@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.cli("repo", "init", REPO_ID)
        self.cli("init")
        (self.repo / "docs").mkdir()
        (self.repo / GUIDE).write_bytes(ORIGINAL)
        (self.repo / OTHER).write_bytes(b"Independent check.\n")
        self.first = self.commit("Record the original evidence")

    def git(self, *words):
        return run([self.git_exe, "-C", self.repo, *words])

    def commit(self, subject):
        self.git("add", "--all")
        self.git("commit", "-qm", subject)
        return self.git("rev-parse", "HEAD").decode().strip()

    def cli(self, *words, body=None, at=None, store=None):
        args = [self.binary, "--git", self.git_exe, "--repo", self.repo,
                "--store", store or self.store]
        if at is not None:
            args.extend(["--at", at])
        data = json.dumps(body).encode() if body is not None else None
        return run([*args, *words], data=data)

    def command(self, *words, **kwargs):
        return json.loads(self.cli(*words, **kwargs))

    def create(self, op, actor, text, *, at=None, **fields):
        return self.command("brief", op, "-", body={"actor": actor, "text": text, **fields}, at=at)

    def body(self, coord, store=None):
        return self.command("event", "get", *at_coordinate(coord), store=store)

    def inspect(self, coord, store=None):
        return self.command("brief", "check", "--coordinate", "-", body=coord, at=self.last, store=store)

    def path(self, name, store=None):
        return self.command("brief", "check", "--path", name, at=self.last, store=store)


def history(case):
    source = case.create("source", "alex", "Original source", path=GUIDE, lines=[2, 3])
    original = case.body(source)
    anchor = original["annotations"]["core/anchors"][0]
    # A legacy producer recorded the same anchor twice. Keep one reported finding.
    duplicate = {**original, "parents": [source["revision_id"]], "annotations": {
        "core/anchors": [anchor, anchor]}}
    evidence = case.command("event", "ingest", "-", body=duplicate)
    decision = case.create("decide", "alex", "Use the original procedure", cites=[evidence])
    retired = case.create("review", "blair", "Original objection", stance="contradicts", to=decision)
    (case.repo / GUIDE).write_bytes(b"New first line.\nThis procedure changed.\n")
    (case.repo / "docs/copy.txt").write_bytes(ORIGINAL)
    case.last = case.commit("Revise the cited procedure")

    # The source head now anchors a different file. An older immutable edition
    # remains usable through the specific branch that still cites it.
    replacement = case.create("source", "alex", "Check another input", path=OTHER, parent=evidence)
    middle = case.create("decide", "alex", "Indirect source", cites=[replacement])
    missing = {**decision, "revision_id": "sha256:" + "0" * 64}
    left = case.create("decide", "alex", "Keep the first procedure", parent=decision,
                       cites=[evidence, missing])
    # Keep the digest but change one field of the permanent key at a time.
    other_keys = ({"origin_store_id": "11111111-1111-4111-8111-111111111111"},
                  {"object_ulid": middle["object_ulid"]})
    mismatched = [{**evidence, **change} for change in other_keys]
    right = case.create("decide", "alex", "Adopt the other check", parent=decision,
                        cites=[middle, *mismatched])
    for change in other_keys:
        target = {**left, **change}
        review = case.create("review", "pat", "Different object", stance="verifies", to=target)
        assert case.body(review)["edges"] == [{"verb": "verifies", "to": target}]
    confirms = case.create("review", "sam", "Confirmed this exact approach", stance="verifies", to=left)
    old = case.create("review", "blair", "Challenge the old procedure", stance="contradicts", to=left)
    current = case.create("review", "blair", "Challenge still applies", stance="contradicts", to=left,
                          parent=old)
    return dict(decision=decision, evidence=evidence, replacement=replacement, left=left, right=right,
                missing=missing, mismatched=mismatched, confirms=confirms, current=current, old=old,
                retired=retired, anchor=anchor)


def same_items(actual, expected):
    def key(o):
        return json.dumps(o, sort_keys=True)
    assert sorted(map(key, actual)) == sorted(map(key, expected)), (actual, expected)


def expected_review(head, coord, actor, verb, text):
    return {"reporting_head": head, "coordinate": coord, "author": {"type": "human", "actor_id": actor},
            "verb": verb, "to": head, "text": text}


def verify_brief(case, h):
    report = case.inspect(h["decision"])
    same_items(report["heads"], [h["left"], h["right"]])
    same_items(report["unresolved"], [{"reporting_head": h["left"], "evidence": h["missing"]}] +
               [{"reporting_head": h["right"], "evidence": pin} for pin in h["mismatched"]])
    same_items(report["reviews"], [
        expected_review(h["left"], h["confirms"], "sam", "verifies", "Confirmed this exact approach"),
        expected_review(h["left"], h["current"], "blair", "contradicts", "Challenge still applies"),
    ])
    anchor = h["anchor"]
    original_blob = case.git("rev-parse", case.first + ":" + GUIDE).decode().strip()
    assert anchor == {"target": {"scheme": "git-path", "repo": REPO_ID, "path": GUIDE},
                      "at": {"commit": case.first, "blob": original_blob,
                             "object_format": "sha1", "lines": [2, 3]}}
    # The right branch's indirect citation must produce no evidence row.
    assert report["evidence"] == [{"reporting_head": h["left"], "evidence": h["evidence"],
                                  **anchor, "comparison_commit": case.last,
                                  "result": {"status": "file_changed"}}], report
    reverse = case.path(GUIDE)
    assert reverse["heads"] == [h["left"]]
    for key in ("reviews", "evidence"):
        same_items(reverse[key], report[key])
    assert case.cli("brief", "open", "-", body=anchor) == PASSAGE
    assert case.git("cat-file", "blob", original_blob) == ORIGINAL

    incoming = case.command("event", "incoming", *at_coordinate(h["left"]))
    assert {(row["source"]["revision_id"], row["current"]) for row in incoming} == {
        (h["old"]["revision_id"], False), (h["confirms"]["revision_id"], True),
        (h["current"]["revision_id"], True)}
    assert case.command("event", "incoming", *at_coordinate(h["decision"]))[0]["source"] == h["retired"]
    mirror = case.root / "receiver"
    packet = case.command("event", "export")
    case.cli("init", store=mirror)
    case.cli("event", "import", "-", body=packet, store=mirror)
    assert case.inspect(h["decision"], store=mirror) == report
    assert case.path(GUIDE, store=mirror) == reverse
    assert case.body(h["evidence"], store=mirror) == case.body(h["evidence"])
    copy = case.create("source", "alex", "Same bytes elsewhere", path="docs/copy.txt")
    # The same path and blob need both a recognized scheme and the bound repository.
    other = {"target": {**anchor["target"], "scheme": "example"}, "at": anchor["at"]}
    foreign = {**anchor, "target": {**anchor["target"], "repo": "950a962c-3b32-4c48-acd3-56e450c1440b"}}
    opaque = {**case.body(h["evidence"]), "parents": [h["evidence"]["revision_id"]],
              "annotations": {"core/anchors": [other, foreign]}}
    opaque_head = case.command("event", "ingest", "-", body=opaque)
    packet = case.command("event", "export")
    for store, target in [(case.store, h["left"]), (mirror, h["right"])]:
        request = {"op": "cas", "ref_key": "refs/choice", "caller": "editor",
                   "request_id": "choose", "expected_generation": 0, "target": target}
        case.cli("ref", "cas", "-", body=request, store=store)
        case.cli("event", "import", "-", body=packet, store=store)
        case.cli("store", "rebuild", store=store)
        assert case.command("ref", "get", "refs/choice", store=store)["target"] == target
        assert case.inspect(h["decision"], store=store) == report
        assert case.body(opaque_head, store=store) == opaque
        # Only the sibling has a Git pin in this repository.
        source_view = case.inspect(opaque_head, store=store)
        sibling, = source_view["evidence"]
        same_items(source_view["heads"], [opaque_head, h["replacement"]])
        assert sibling["reporting_head"] == h["replacement"]
        assert sibling["target"]["path"] == OTHER
        row, = case.path("docs/copy.txt", store=store)["evidence"]
        assert row["evidence"] == copy and row["at"]["blob"] == original_blob
        assert case.path(GUIDE, store=store) == reverse
    # One tree entry must still be compared separately to old and current pins.
    latest = case.create("source", "alex", "Current procedure", path=GUIDE)
    rows = case.path(GUIDE)["evidence"]
    same_items([(row["evidence"], row["result"]["status"]) for row in rows],
               [(h["evidence"], "file_changed"), (latest, "file_unchanged")])
    return "brief"


def compare_readers(case, coord):
    # Freeze the public inputs before running either reconstruction.
    packet = case.root / "packet.json"
    shared = case.root / "decision.json"
    packet.write_bytes(case.cli("event", "export"))
    shared.write_text(json.dumps(coord), encoding="utf-8")
    independent = json.loads(run([
        sys.executable, ROOT / "tools/read_handoff.py", "--packet", packet, "--coordinate", shared,
        "--repo", case.repo, "--repo-id", REPO_ID, "--at", case.last, "--git", case.git_exe,
    ]))
    report = case.inspect(coord)
    passages = []
    for row in report["evidence"]:
        anchor = {"target": row["target"], "at": row["at"]}
        passages.append({"reporting_head": row["reporting_head"], "evidence": row["evidence"], **anchor,
                         "bytes_hex": case.cli("brief", "open", "-", body=anchor).hex()})
    observed = {"decision": {"coordinate": coord, "body": case.body(coord)}, "report": report,
                "passages": passages}
    assert_same(observed, independent)
    return observed


def verify_readback(case, h):
    from wire_fixtures import revision
    first = compare_readers(case, h["decision"])
    assert [p["bytes_hex"] for p in first["passages"]] == [PASSAGE.hex()]
    # Change only the reviewing agent's identity in a new snapshot and
    # verify the changed attribution survives the public exchange.
    case.create("review", "morgan", "Challenge still applies", parent=h["current"],
                stance="contradicts", to=h["left"])
    second = compare_readers(case, h["decision"])
    assert {r["author"]["actor_id"] for r in second["report"]["reviews"]} == {"morgan", "sam"}
    assert second["passages"] == first["passages"]
    # Pin a different part of exactly the same original bytes and compare again.
    source = case.create("source", "alex", "Opening line", path=GUIDE, lines=[1, 1], at=case.first)
    decision = case.create("decide", "alex", "Consider the opening line", cites=[source])
    changed = compare_readers(case, decision)
    assert [p["bytes_hex"] for p in changed["passages"]] == [b"First line.\r\n".hex()]
    assert changed["report"]["evidence"][0]["evidence"] == source

    packet = case.root / "packet.json"
    nested = [sys.executable, ROOT / "tools/read_handoff.py", "--coordinate", case.root / "decision.json",
              "--repo", case.repo / "docs", "--at", case.last, "--git", case.git_exe, "--repo-id"]
    reader = [*nested, REPO_ID]
    hook = dict(os.environ, GIT_DIR=str(case.root / "unrelated.git"), GIT_WORK_TREE=str(case.root))
    readback = subprocess.run([*reader, "--packet", packet], env=hook, check=True, capture_output=True)
    assert_same(changed, json.loads(readback.stdout))
    conflict = subprocess.run([*nested, REPO_ID[:-1] + "0", "--packet", packet], capture_output=True)
    assert conflict.returncode and b"declaration differs" in conflict.stderr
    modified = json.loads(packet.read_bytes())
    body = {**changed["decision"]["body"], "parents": [decision["revision_id"]],
            "annotations": {"example/data": {"": 1}}}
    modified["events"].append({"body": body, "revision_id": revision(body)})
    bad_packet = case.root / "empty-key.json"
    bad_packet.write_text(json.dumps(modified), encoding="utf-8")
    proc = subprocess.run([*reader, "--packet", bad_packet], capture_output=True)
    assert proc.returncode and b"Invalid JSON member name" in proc.stderr and not proc.stdout

    # Git can report "missing" on stdout and corruption on stderr with exit 0.
    # This loose blob only belongs to this disposable repository.
    blob = changed["passages"][0]["at"]["blob"]
    loose = case.repo / ".git" / "objects" / blob[:2] / blob[2:]
    loose.chmod(0o600)
    loose.write_bytes(b"corrupt loose object")
    proc = subprocess.run([*reader, "--packet", packet], capture_output=True)
    assert proc.returncode and b"Git read failed" in proc.stderr and not proc.stdout
    return "readback"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", required=True, type=Path)
    parser.add_argument("--git", default=os.environ.get("TRAIL_GIT", "git"))
    parser.add_argument("--group", choices=("brief", "readback", "all"), default="all")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    isolate_git(args.git)
    completed = []
    with tempfile.TemporaryDirectory(prefix="trail-brief-") as home:
        case = Case(Path(home), args.bin.resolve(strict=True), args.git)
        h = history(case)
        if args.group in ("brief", "all"):
            completed.append(verify_brief(case, h))
            print("PASS brief: forks, exact citations, current reviews, path lookup and mirror")
        if args.group in ("readback", "all"):
            completed.append(verify_readback(case, h))
            print("PASS readback: independent reconstruction, changed authorship and passage bytes")
    if args.group == "all":
        finish("brief_cases", completed, ("brief", "readback"))
    else:
        assert completed == [args.group], completed


if __name__ == "__main__":
    main()
