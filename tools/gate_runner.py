"""Bind each stage result to one candidate and one invocation."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import uuid


def source_digest(root):
    # Exclude build outputs and local configuration. Include the gate implementation
    # and workflow, since changing either changes the meaning of a green result.
    files = [p for name in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "lean-toolchain")
             if (p := root / name).is_file()]
    for name in ("src", "crates", "tools", "tests", "proofs", "fixtures", "experiments", ".github"):
        files.extend(p for p in (root / name).rglob("*") if p.is_file()
                     and "__pycache__" not in p.parts and "target" not in p.parts
                     and p.name not in {".DS_Store", "tree_race_measurements.json"})
    result = hashlib.sha256()
    for file in sorted(files):
        result.update(file.relative_to(root).as_posix().encode() + b"\0")
        result.update(hashlib.sha256(file.read_bytes()).digest())
    return result.hexdigest()


def evaluate(required, receipts, candidate, run_id):
    if any(row["candidate"] != candidate or row["run"] != run_id for row in receipts):
        return "fail"
    counts = Counter(row["stage"] for row in receipts)
    if counts.keys() - set(required) or any(n != 1 for n in counts.values()):
        return "fail"
    if any(row["status"] != "pass" for row in receipts):
        return "fail"
    return "pass" if counts.keys() == set(required) else "hold"


def execute(profile, required, actions, candidate, report_path):
    run_id = uuid.uuid4().hex
    report = {"profile": profile, "candidate": candidate, "run": run_id,
              "required": required, "checks": [], "status": "hold"}
    # Exclusive creation prevents an earlier pass from becoming this run's evidence.
    output = Path(report_path).open("x", encoding="utf-8") if report_path else None
    try:
        for name in required:
            if name not in actions:
                raise RuntimeError(f"Missing required implementation: {name}")
            print(f"== {name} ==", flush=True)
            row = {"stage": name, "candidate": candidate, "run": run_id, "status": "fail"}
            report["checks"].append(row)
            try:
                evidence = actions[name]()
                if evidence is not None:
                    row["evidence"] = evidence
                row["status"] = "pass"
            except Exception as exc:
                row["error"] = str(exc)
                raise
    finally:
        report["status"] = evaluate(required, report["checks"], candidate, run_id)
        if output:
            with output:
                json.dump(report, output, indent=2)
                output.write("\n")
    if report["status"] != "pass":
        raise RuntimeError(f"{profile}: {report['status']}")
    return report
