"""Optionally report completed native checks after verification and cleanup."""
import hashlib
import os
from pathlib import Path
import re
import sys


def write_junit(suite, classname, completed):
    directory = os.environ.get("TRAIL_JUNIT_DIR")
    if not directory:
        return
    from xml.etree import ElementTree

    root = ElementTree.Element("testsuite", name=suite, tests=str(len(completed)))
    for name in completed:
        # Keelume rejects controls and XML 1.0 cannot represent every filename.
        if re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]", name):
            print(f"JUnit {suite} unavailable: unrepresentable case name", file=sys.stderr)
            return
        ElementTree.SubElement(root, "testcase", classname=classname, name=name)
    data = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
    report = Path(directory) / f"{suite}.xml"
    try:
        with report.open("xb") as output:
            output.write(data)
        # A file can exist even if close failed. Issue the digest only after success.
        digest = hashlib.sha256(data).hexdigest()
        if step := os.environ.get("GITHUB_OUTPUT"):
            try:
                with open(step, "a", encoding="utf-8") as outputs:
                    print(f"{suite}_sha256={digest}", file=outputs)
            except OSError:
                # A failed close can leave a readable digest. Withdraw our file.
                report.unlink()
                raise
    except OSError as error:
        print(f"JUnit {suite} unavailable: {type(error).__name__}", file=sys.stderr)
        return
    print(f"JUnit {suite} SHA-256 {digest}")
