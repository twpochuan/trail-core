"""Compare the published Draft 2 examples with independent bytes and the real CLI."""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures/event-2-draft"
DOC_EVENT = re.compile(
    r"\*\*(S1|D1|R1|R2)\.[^\n]+?Revision ID `(sha256:[0-9a-f]{64})`\.\n\n"
    r"```json\n(.*?)\n```", re.DOTALL
)


def canonical(body):
    # The fixture profile has ASCII keys, integer numbers and Unicode scalar values.
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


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


def check(binary, directory):
    client = Client(binary, directory)
    client.run("init")
    doc = (ROOT / "docs/m1-contract.md").read_text(encoding="utf-8")
    labels = json.loads((FIXTURES / "valid/ids.json").read_bytes())
    matches = DOC_EVENT.findall(doc)
    assert [name for name, _, _ in matches] == ["S1", "D1", "R1", "R2"]
    records = {}
    for name, digest, documented in matches:
        path = FIXTURES / "valid" / (name + ".json")
        body = json.loads(path.read_bytes())
        expected = path.with_suffix(".jcs").read_bytes()
        assert body == json.loads(documented)
        assert canonical(body) == expected and revision(body) == labels[name] == digest
        assert json.loads(client.run("event", "ingest", path)) == {**body["object"], "revision_id": digest}
        assert client.ingest(body) == digest
        assert client.read(body, digest) == expected + b"\n"
        records[name] = body

    source = records["S1"]
    # Same parent and permanent key, different Unicode scalar sequences.
    child = {**source, "parents": [labels["S1"]],
             "annotations": {"custom/data": {"nested": 1}, "core/anchors": [
                 {"target": {"scheme": "example", "key": "k"}, "at": {"snapshot": "v"}}]}}
    left = {**child, "text": "\u00e9"}
    right = {**child, "text": "e\u0301"}
    assert client.ingest(left) != client.ingest(right)
    assert client.read(right, revision(right)) == canonical(right) + b"\n"
    assert client.read(source, labels["S1"]) == canonical(source) + b"\n"

    # Array order contributes to identity, including inside unfamiliar annotations.
    forward = {**child, "annotations": {"custom/data": [1, 2]}}
    backward = {**child, "annotations": {"custom/data": [2, 1]}}
    assert client.ingest(forward) != client.ingest(backward)
    future = json.loads((FIXTURES / "invalid/unsupported-format.json").read_bytes())
    for invalid, code in [
        (future, "unsupported_event_format"),
        ({**source, "object": {**source["object"], "object_ulid": "not-a-ulid"}}, "invalid_event"),
        ({**source, "kind": "invalid"}, "invalid_event"),
        ({**source, "annotations": {"no_namespace": 1}}, "invalid_event"),
        ({**records["D1"], "edges": records["D1"]["edges"] * 2}, "invalid_event"),
        ({**child, "parents": sorted([labels["D1"], labels["S1"]], reverse=True)}, "invalid_event"),
        ({**child, "annotations": {"core/anchors": [{"target": {"scheme": "git-path"}, "at": {}}]}},
         "invalid_event"),
    ]:
        client.run("event", "ingest", "-", data=canonical(invalid), error=code)
        client.read(invalid, revision(invalid), error="revision_not_found")

    table = json.loads((FIXTURES / "invalid/annotation-values.json").read_bytes())
    template = canonical({**child, "annotations": {"test/value": "REPLACE"}})
    for expression in table.values():
        client.run("event", "ingest", "-", data=template.replace(b'"REPLACE"', expression.encode()),
                   error="invalid_event")
    client.run("event", "ingest", "-", data=template.replace(b"REPLACE", b"\xff"), error="invalid_event")

    case = json.loads((FIXTURES / "cas/claim.json").read_bytes())
    assert case["target"] == {**records["D1"]["object"], "revision_id": labels["D1"]}
    print("Draft 2 fixtures, recorded hashes, exact CLI readback and input errors passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="trail-wire-") as store:
        check(args.bin.resolve(strict=True), store)
