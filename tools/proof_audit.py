"""Check compiler-reported dependencies of each committed model theorem."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = (ROOT / "lean-toolchain").read_text().strip()
REQUIRED = {
    "Trail.stale_rejected", "Trail.two_from_same_generation", "Trail.ranked_acyclic",
    "Trail.published_or_unchanged_is_acyclic", "Trail.left_only_safe", "Trail.right_only_safe",
    "Trail.independent_publications_can_cycle",
    "Trail.replay_preserves_authority", "Trail.changed_intent_rejected",
    "Trail.clear_reclaim_and_replay", "Trail.compatible_union",
    "Trail.exchange_order_and_retry", "Trail.exact_pins_preserved",
    "Trail.heads_form_antichain",
}
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}


def audit(lean, module, expected, temp):
    # Queries in the temporary directory cannot discover the repository pin.
    env = dict(os.environ, LEAN_PATH=str(temp), ELAN_TOOLCHAIN=TOOLCHAIN)
    subprocess.run([lean, "-DwarningAsError=true", "-o", temp / (module.stem + ".olean"), module.name],
                   cwd=module.parent, env=env, check=True, stdout=subprocess.DEVNULL)
    query = temp / "FoundationAudit.lean"
    query.write_text("import " + module.stem + "\n" +
                     "".join("#print axioms " + n + "\n" for n in sorted(expected)), encoding="utf-8")
    output = subprocess.check_output([lean, "-DwarningAsError=true", query.name],
                                     cwd=temp, env=env, text=True)
    seen = set()
    for line in re.sub(r",\n\s+", ", ", output.strip()).splitlines():
        match = re.fullmatch(r"'([^']+)' (?:depends on axioms: \[([^\]]*)\]|does not depend on any axioms)", line)
        if not match or match[1] in seen:
            raise ValueError(f"Unexpected audit record: {line}")
        name, axioms = match.groups()
        seen.add(name)
        extra = {a.strip() for a in (axioms or "").split(",") if a.strip()} - ALLOWED
        if extra:
            raise ValueError(f"{name}: unexpected axioms {sorted(extra)}")
    if seen != expected:
        raise ValueError(f"Theorem inventory differs: {sorted(seen ^ expected)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lean", required=True)
    args = parser.parse_args()
    version = TOOLCHAIN.split(":v")[-1]
    actual = subprocess.check_output([args.lean, "--version"], cwd=ROOT, text=True)
    if f"version {version}," not in actual:
        parser.error(f"expected Lean {version}, found {actual.strip()}")
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        audit(args.lean, ROOT / "proofs/TreeAdmission.lean", REQUIRED, temp)
        bad = temp / "Assumed.lean"
        bad.write_text("axiom unchecked : False\ntheorem claimed : False := unchecked\n", encoding="utf-8")
        try:
            audit(args.lean, bad, {"claimed"}, temp)
        except ValueError as exc:
            if str(exc) != "claimed: unexpected axioms ['unchecked']":
                raise
        else:
            raise SystemExit("Lean audit accepted an unapproved axiom")
    print(f"PASS: audited {len(REQUIRED)} model theorems; rejected the planted axiom")


if __name__ == "__main__":
    main()
