"""Independently read one validated event packet and immutable Git handoff."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def load_json(path):
    def fields(pairs):
        result = {}
        for name, value in pairs:
            if not name or name in result or any(not 0x21 <= ord(char) <= 0x7e for char in name):
                raise ValueError("Invalid JSON member name")
            result[name] = value
        return result

    def integer(text):
        number = int(text)
        if text != str(number) or abs(number) > 9007199254740991:
            raise ValueError("Invalid wire integer")
        return number

    def invalid(text):
        raise ValueError("Invalid wire number: " + text)

    return json.loads(path.read_bytes().decode("utf-8"), object_pairs_hook=fields,
                      parse_int=integer, parse_float=invalid, parse_constant=invalid)


def key(coord):
    return coord["origin_store_id"], coord["object_ulid"], coord["revision_id"]


def coordinate(triple):
    return dict(zip(("origin_store_id", "object_ulid", "revision_id"), triple))


def history(packet):
    if set(packet) != {"format", "events"} or packet["format"] != "trail-core/packet/1":
        raise ValueError("Expected an exported trail-core/packet/1")
    events, parents = {}, set()
    for record in packet["events"]:
        body = record["body"]
        if set(record) != {"revision_id", "body"} or body["format"] != "trail-core/event/2-draft":
            raise ValueError("Unsupported event record")
        digest = "sha256:" + hashlib.sha256(canonical(body)).hexdigest()
        if record["revision_id"] != digest:
            raise ValueError("Claimed event digest differs from canonical bytes")
        where = key(dict(body["object"], revision_id=digest))
        events[where] = body
        parents.update((*where[:2], revision) for revision in body["parents"])
    if parents - events.keys():
        raise ValueError("Ancestry is incomplete at the supplied cut")
    return events, set(events) - parents


class ObservationError(ValueError):
    def __init__(self, status, **details):
        super().__init__(status)
        self.result = dict(status=status, **details)


class Repository:
    def __init__(self, args):
        self.command = [str(args.git), "--no-lazy-fetch", "--no-replace-objects", "-C", str(args.repo)]
        # A hook's repository and object database must not override --repo.
        self.env = os.environ.copy()
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                     "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                     "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
                     "GIT_PREFIX", "GIT_INTERNAL_SUPER_PREFIX", "GIT_NAMESPACE",
                     "GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"):
            self.env.pop(name, None)
        self.read("--version")
        self.format = self.read("rev-parse", "--show-object-format=storage").decode().strip()
        self.oid_length = {"sha1": 40, "sha256": 64}[self.format]
        self.repo_id = args.repo_id
        if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", self.repo_id):
            raise ValueError("Invalid repository ID")
        binding = args.binding or args.at
        self.require_oid(binding)
        try:
            oid = self.file_at(binding, ".trail/repo-id")
        except ObservationError as error:
            if error.result["status"] != "path_missing":
                raise
        else:
            contents = self.blob(oid)
            if contents not in [self.repo_id.encode() + suffix for suffix in (b"", b"\n", b"\r\n")]:
                raise ValueError("The tracked repository declaration differs from the supplied binding")

    def read(self, *args, data=None):
        result = subprocess.run([*self.command, *args], input=data, capture_output=True, env=self.env)
        if result.returncode or result.stderr:
            raise ValueError("Git read failed: " + result.stderr.decode(errors="replace").strip())
        return result.stdout

    def require_oid(self, value):
        if not re.fullmatch(r"[0-9a-f]{%d}" % self.oid_length, value):
            raise ValueError("Supply an immutable full Git object ID")

    def kind(self, oid):
        self.require_oid(oid)
        result = self.read("cat-file", "--batch-check=%(objecttype)", data=oid.encode() + b"\n")
        record = result.removesuffix(b"\r\n") if result.endswith(b"\r\n") else result.removesuffix(b"\n")
        return None if record == oid.encode() + b" missing" else record

    def file_at(self, commit, path):
        if self.kind(commit) != b"commit":
            raise ObservationError("commit_unavailable")
        header = self.read("cat-file", "commit", commit).partition(b"\n")[0]
        if not header.startswith(b"tree "):
            raise ValueError("Invalid Git commit header")
        tree = header[5:].decode("ascii")
        components = path.split("/")
        if any(x in ("", ".", "..") or "\x00" in x for x in components):
            raise ValueError("Invalid repository-relative path")
        for index, part in enumerate(components):
            if self.kind(tree) is None:
                raise ObservationError("object_unavailable")
            entries = self.read("ls-tree", "--full-tree", "-z", tree)
            wanted = part.encode("utf-8")
            for entry in entries.split(b"\0"):
                metadata, separator, name = entry.partition(b"\t")
                if separator and name == wanted:
                    mode, _, raw_oid = metadata.split(b" ")
                    break
            else:
                raise ObservationError("path_missing")
            oid = raw_oid.decode("ascii")
            kind = {b"100644": "file", b"100755": "file", b"040000": "tree",
                    b"120000": "symlink", b"160000": "gitlink"}[mode]
            if index == len(components) - 1 and kind == "file":
                return oid
            if index == len(components) - 1 or kind != "tree":
                raise ObservationError("unsupported_entry_type", component=part, entry_type=kind)
            tree = oid

    def blob(self, oid):
        if self.kind(oid) is None:
            raise ObservationError("object_unavailable")
        return self.read("cat-file", "blob", oid)

    def inspect(self, target, pin, comparison):
        if pin["object_format"] != self.format:
            return None, {"status": "object_format_mismatch"}
        if self.kind(comparison) != b"commit":
            return None, {"status": "commit_unavailable"}
        try:
            actual = self.file_at(comparison, target["path"])
            observation = {"status": "file_unchanged" if actual == pin["blob"] else "file_changed"}
        except ObservationError as error:
            observation = error.result
        return comparison, observation

    def passage(self, target, pin):
        if pin["object_format"] != self.format:
            raise ObservationError("object_format_mismatch")
        if self.file_at(pin["commit"], target["path"]) != pin["blob"]:
            raise ObservationError("pin_mismatch")
        data = self.blob(pin["blob"])
        if "lines" not in pin:
            return data
        first, last = pin["lines"]
        parts = data.split(b"\n")
        lines = [line + b"\n" for line in parts[:-1]]
        if parts[-1]:
            lines.append(parts[-1])
        if not 1 <= first <= last <= len(lines):
            raise ObservationError("invalid_line_range")
        return b"".join(lines[first - 1:last])


def reconstruct(packet, decision, repo, comparison):
    repo.require_oid(comparison)
    events, heads = history(packet)
    if set(decision) != {"origin_store_id", "object_ulid", "revision_id"}:
        raise ValueError("Expected an exact three-field decision coordinate")
    initial = key(decision)
    if initial not in events:
        raise ValueError("The shared coordinate is absent from this packet")
    selected = sorted(h for h in heads if h[:2] == initial[:2])
    report = {"heads": [coordinate(h) for h in selected], "reviews": [], "evidence": [], "unresolved": []}
    passages = []
    for h in selected:
        head = coordinate(h)
        cited = {key(e["to"]) for e in events[h]["edges"] if e["verb"] == "cites"}
        for ref in sorted(cited | {h}):
            source = coordinate(ref)
            if ref not in events:
                report["unresolved"].append(dict(reporting_head=head, evidence=source))
                continue
            anchors = events[ref]["annotations"].get("core/anchors", [])
            seen = set()
            for anchor in anchors:
                target, pin = anchor["target"], anchor["at"]
                if target["scheme"] != "git-path" or target["repo"] != repo.repo_id:
                    continue
                ident = canonical([target, pin])
                if ident in seen:
                    continue
                seen.add(ident)
                row = dict(reporting_head=head, evidence=source, target=target, at=pin)
                commit, result = repo.inspect(target, pin, comparison)
                report["evidence"].append(dict(row, comparison_commit=commit, result=result))
                try:
                    passage = {"bytes_hex": repo.passage(target, pin).hex()}
                except ObservationError as error:
                    passage = {"error": error.result["status"]}
                passages.append(dict(row, **passage))
    selected_keys = set(selected)
    for other in sorted(heads):
        body = events[other]
        for edge in body["edges"]:
            if edge["verb"] in ("verifies", "contradicts") and key(edge["to"]) in selected_keys:
                report["reviews"].append(dict(reporting_head=edge["to"], coordinate=coordinate(other),
                                              author=body["origin"], verb=edge["verb"],
                                              to=edge["to"], text=body["text"]))
    return dict(decision=dict(coordinate=decision, body=events[initial]), report=report, passages=passages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", required=True, type=Path)
    parser.add_argument("--coordinate", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--repo-id", required=True)
    parser.add_argument("--at", required=True, help="immutable full comparison commit ID")
    parser.add_argument("--binding", help="immutable binding commit ID (defaults to --at)")
    parser.add_argument("--git", default="git", help="Git executable supporting --no-lazy-fetch")
    args = parser.parse_args()
    try:
        result = reconstruct(load_json(args.packet), load_json(args.coordinate), Repository(args), args.at)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot reconstruct handoff: {exc}\n")
    json.dump(result, sys.stdout, sort_keys=True)
    print()


if __name__ == "__main__":
    main()
