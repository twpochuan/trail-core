"""Run the CrateLens architecture check and optionally audit the Lean model."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="run only the policy checks (the default)")
    parser.add_argument("--lean", nargs="?", const="", metavar="PATH",
                        help="also audit the Lean model, optionally using the specified executable")
    args = parser.parse_args()
    if not shutil.which("cratelens"):
        parser.exit(1, "Install CrateLens v0.1.1 and add cratelens to PATH (see README.md).\n")
    subprocess.run(["cratelens", "check", "--config", "cratelens.toml", "--strict-waivers"],
                   cwd=ROOT, check=True)
    if args.lean is not None and not args.fast:
        lean = args.lean or os.environ.get("LEAN") or shutil.which("lean") or str(
            Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean"))
        subprocess.run([sys.executable, "-B", "tools/proof_audit.py", "--lean", lean],
                       cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
