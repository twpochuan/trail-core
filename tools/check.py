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
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--fast", action="store_true", help="run only CrateLens (the default)")
    checks.add_argument("--lean", nargs="?", const="", metavar="PATH",
                        help="also audit the Lean model, optionally using the specified executable")
    args = parser.parse_args()
    if not shutil.which("rustup") or not shutil.which("cratelens"):
        parser.exit(1, "Install rustup and CrateLens v0.2.0 (see README.md).\n")
    # The CrateLens driver requires its own exact compiler version.
    result = subprocess.run(
        ["rustup", "run", "1.100.1", "cratelens", "check", "--config", "cratelens.toml",
         "--strict-waivers"],
        cwd=ROOT,
    )
    if result.returncode:
        parser.exit(result.returncode)
    if args.lean is not None:
        lean = args.lean or os.environ.get("LEAN") or shutil.which("lean") or str(
            Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean"))
        subprocess.run([sys.executable, "-B", "tools/proof_audit.py", "--lean", lean],
                       cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
