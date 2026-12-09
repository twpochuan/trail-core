"""Check physical line counts in tracked production Rust source files."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MAIN = Path("src/main.rs")


def check(root):
    files = subprocess.check_output([
        "git", "ls-files", "-z", "--", ":(glob)src/**/*.rs", ":(glob)crates/*/src/**/*.rs"
    ], cwd=root)
    paths = [Path(os.fsdecode(path)) for path in files.split(b"\0") if path]
    if MAIN not in paths:
        raise ValueError(f"missing tracked production entry point {MAIN}")
    main_lines = 0
    passed = True
    for path in sorted(paths):
        raw = (root / path).read_bytes()
        lines = raw.count(b"\n") + int(bool(raw) and not raw.endswith(b"\n"))
        if path == MAIN:
            main_lines = lines
            if lines > 200:
                print(f"ERROR {path}: {lines} physical lines (maximum 200)")
                passed = False
        elif lines > 450:
            print(f"NOTICE {path}: {lines} physical lines. Explain its responsibilities "
                  "in the PR and review a split.")
    if passed:
        print(f"OK checked {len(paths)} tracked production Rust files, {MAIN} has {main_lines} physical lines")
    return passed


def controls():
    other = Path("crates/trail-store/src/lib.rs")
    with tempfile.TemporaryDirectory(prefix="trail-lines-") as temp:
        root = Path(temp)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        for path in [MAIN, other]:
            (root / path).parent.mkdir(parents=True)
            (root / path).touch()
        subprocess.run(["git", "add", "--", MAIN, other], cwd=root, check=True)
        for main, lib, status in [(200, 450, 0), (200, 451, 0), (201, 450, 1)]:
            for path, count in [(MAIN, main), (other, lib)]:
                # CRLF plus an unterminated final line still denotes exactly count lines.
                (root / path).write_bytes(b"//\r\n" * (count - 1) + b"//")
            result = subprocess.run([sys.executable, __file__, "--root", root],
                                    capture_output=True, text=True)
            warning = f"NOTICE {other}: {lib} physical lines"
            error = f"ERROR {MAIN}: {main} physical lines"
            if (result.returncode != status or ("NOTICE " in result.stdout) != (lib > 450)
                    or (lib > 450 and warning not in result.stdout)
                    or (main > 200 and error not in result.stdout)):
                raise ValueError(f"unexpected result for {main}/{lib}: {result.stdout}{result.stderr}")
            print(f"OK line control: {MAIN}={main}, {other}={lib}, exit {status}")
            if result.stdout.strip():
                print(result.stdout.strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    try:
        if not check(args.root):
            sys.exit(1)
        if args.controls:
            controls()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"FAIL line count: {exc}\n")
