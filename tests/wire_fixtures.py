"""Compare the published Draft 2 examples with independent bytes and the real CLI."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from read_handoff import canonical, load_json

FIXTURES = ROOT / "fixtures/event-2-draft"
DOC_EVENT = re.compile(
    r"\*\*(S1|D1|R1|R2)\.[^\n]+?Revision ID `(sha256:[0-9a-f]{64})`\.\n\n"
    r"```json\n(.*?)\n```", re.DOTALL
)


def revision(body):
    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


class Client:
    def __init__(self, binary, directory):
        self.command = [binary, "--store", directory]

    def run(self, *words, data=None, error=None):
        proc = subprocess.run([*self.command, *words], input=data, capture_output=True)
        if error is None:
            if proc.returncode:
                raise AssertionError((words, proc.returncode, proc.stderr))
        else:
            if proc.returncode == 0 or json.loads(proc.stderr)["code"] != error:
                raise AssertionError((words, error, proc.returncode, proc.stdout, proc.stderr))
        return proc.stdout

    def read(self, body, rev, **options):
        key = body["object"]
        return self.run("event", "get", key["origin_store_id"], key["object_ulid"],
                        "--rev", rev, **options)

    def ingest(self, body):
        coord = json.loads(self.run("event", "ingest", "-", data=canonical(body)))
        assert coord == {**body["object"], "revision_id": revision(body)}
        return coord["revision_id"]


def check_reader():
    doc = (ROOT / "docs/m1-contract.md").read_text(encoding="utf-8")
    labels = json.loads((FIXTURES / "valid/ids.json").read_bytes())
    matches = DOC_EVENT.findall(doc)
    assert [name for name, _, _ in matches] == ["S1", "D1", "R1", "R2"]
    records = {}
    for name, digest, documented in matches:
        path = FIXTURES / "valid" / (name + ".json")
        body = load_json(path)
        expected = path.with_suffix(".jcs").read_bytes()
        assert canonical(json.loads(documented)) == expected
        assert canonical(body) == expected and revision(body) == labels[name] == digest
        records[name] = body

    def unique_names(pairs):
        entries = {}
        for name, code in pairs:
            if name in entries:
                raise ValueError(f"Duplicate fixture name: {name}")
            entries[name] = code
        return entries

    folder = FIXTURES / "invalid"
    invalid = json.loads((folder / "expected.json").read_bytes(), object_pairs_hook=unique_names)
    assert isinstance(invalid, dict) and invalid, "Expected a nonempty object"
    files = {p.name for p in folder.iterdir() if p.is_file()} - {"expected.json", ".DS_Store"}
    assert files == invalid.keys(), files ^ invalid.keys()
    for name, code in invalid.items():
        assert code in ("invalid_event", "unsupported_event_format"), (name, code)
        path = folder / name
        if code == "unsupported_event_format":
            body = load_json(path)
            canonical(body)
            tag = body["format"]
            assert isinstance(tag, str) and tag != records["S1"]["format"], name
            continue
        # Encoding also rejects surrogate escapes accepted by Python's JSON decoder.
        try:
            canonical(load_json(path))
        except ValueError:
            continue
        raise AssertionError(f"The reader accepted a malformed wire input: {name}")
    print("Independent Draft 2 byte, digest and lexical checks passed.")
    return records, labels, invalid


def check(binary, directory, records, labels, expected):
    client = Client(binary, directory)
    client.run("init")
    identity = []
    for name, body in records.items():
        path = FIXTURES / "valid" / (name + ".json")
        digest = labels[name]
        ingested = json.loads(client.run("event", "ingest", path))
        assert ingested == {**body["object"], "revision_id": digest}
        replayed = client.ingest(body)
        assert replayed == digest
        assert client.read(body, digest) == path.with_suffix(".jcs").read_bytes() + b"\n"
        identity.append(name)

    before = client.run("event", "export")
    rejected = {}
    for name, code in expected.items():
        path = FIXTURES / "invalid" / name
        rejected[path.name] = client.run("event", "ingest", path, error=code)
    assert client.run("event", "export") == before

    source = records["S1"]
    # Same parent and permanent key, different Unicode scalar sequences.
    child = {**source, "parents": [labels["S1"]],
             "annotations": {"custom/data": {"nested": 1}, "core/anchors": [
                 {"target": {"scheme": "example", "key": "k"}, "at": {"snapshot": "v"}}]}}
    left = {**child, "text": "\u00e9"}
    right = {**child, "text": "e\u0301"}
    left_rev, right_rev = client.ingest(left), client.ingest(right)
    assert left_rev != right_rev
    assert client.read(right, revision(right)) == canonical(right) + b"\n"
    assert client.read(source, labels["S1"]) == canonical(source) + b"\n"
    identity.append("unicode")

    # Array order contributes to identity, including inside unfamiliar annotations.
    forward = {**child, "annotations": {"custom/data": [1, 2]}}
    backward = {**child, "annotations": {"custom/data": [2, 1]}}
    forward_rev, backward_rev = client.ingest(forward), client.ingest(backward)
    assert forward_rev != backward_rev
    identity.append("array_order")
    for name, invalid in [
        ("bad_ulid", {**source, "object": {**source["object"], "object_ulid": "not-a-ulid"}}),
        ("bad_kind", {**source, "kind": "invalid"}),
        ("bad_annotation", {**source, "annotations": {"no_namespace": 1}}),
        ("duplicate_edge", {**records["D1"], "edges": records["D1"]["edges"] * 2}),
        ("unsorted_parents", {**child, "parents": sorted([labels["D1"], labels["S1"]], reverse=True)}),
        ("bad_anchor", {**child, "annotations": {"core/anchors": [
            {"target": {"scheme": "git-path"}, "at": {}}]}}),
    ]:
        client.run("event", "ingest", "-", data=canonical(invalid), error="invalid_event")
        client.read(invalid, revision(invalid), error="revision_not_found")
        identity.append(name)

    case = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    assert case["target"] == {**records["D1"]["object"], "revision_id": labels["D1"]}
    return rejected.keys(), identity


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, help="Also exercise a compatible CLI")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Python assertions are required")
    records, labels, expected = check_reader()
    if args.bin:
        with tempfile.TemporaryDirectory(prefix="trail-wire-") as store:
            completed, identity = check(args.bin.resolve(strict=True), store, records, labels, expected)
        assert completed == expected.keys(), expected.keys() ^ completed
        assert identity == [
            "S1", "D1", "R1", "R2", "unicode", "array_order",
            "bad_ulid", "bad_kind", "bad_annotation", "duplicate_edge", "unsorted_parents", "bad_anchor",
        ], identity
        print("Draft 2 fixtures, recorded hashes, exact CLI readback and input errors passed.")
        if directory := os.environ.get("TRAIL_JUNIT_DIR"):
            # Isolated Python omits the script directory from the import path.
            sys.path.insert(0, str(ROOT / "tests"))
            from native_junit import write_junit
            write_junit(directory, "wire", "invalid", completed)
            write_junit(directory, "identity", "tests.wire_fixtures", identity)
