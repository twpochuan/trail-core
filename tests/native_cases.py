"""Check native completion before optionally publishing a full suite."""
import os


def finish(suite, completed, expected, *, report=True):
    if not __debug__:
        raise SystemExit("Python assertions are required")
    assert expected and len(expected) == len(set(expected)), expected
    assert len(completed) == len(expected) and set(completed) == set(expected), (completed, expected)
    if report and (directory := os.environ.get("TRAIL_JUNIT_DIR")):
        from native_junit import write_junit
        write_junit(directory, suite, "tests." + suite, completed)
