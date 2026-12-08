"""Run the retained architecture policy checks and the independent Lean model audit."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="only check the architecture policy engine")
    parser.add_argument("--lean", default=os.environ.get("LEAN"), help="path to pinned Lean or elan shim")
    args = parser.parse_args()
    subprocess.run(["node", "--test", "tools/architecture/keelume/engine/policy.test.mjs"],
                   cwd=ROOT, check=True)
    if not args.fast:
        lean = args.lean or shutil.which("lean") or str(
            Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean"))
        subprocess.run([sys.executable, "-B", "tools/proof_audit.py", "--lean", lean],
                       cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
