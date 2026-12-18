"""Exercise Foundation routing against local Git history without GitHub."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from git_environment import isolate_git

SCOPE = Path(__file__).resolve().parents[1] / "tools/ci_scope.py"


class ScopeCases(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Local test")
        self.git("config", "user.email", "test@example.org")
        self.base = self.commit("README.md", "docs/m1-contract.md", "src/main.rs")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def commit(self, *paths):
        for name in paths:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as output:
                output.write("change\n")
        if paths:
            self.git("add", "-A")
        self.git("commit", "--allow-empty", "-qm", "Snapshot")
        return self.git("rev-parse", "HEAD")

    def check(self, expected, **overrides):
        env = dict(os.environ, GITHUB_EVENT_NAME="push", GITHUB_SHA=self.git("rev-parse", "HEAD"),
                   BASE=self.base, SUBMITTED="")
        env.update(overrides)
        result = subprocess.run([sys.executable, "-B", SCOPE], cwd=self.repo, env=env,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, f"docs_only={str(expected).lower()}\n", result.stderr)

    def test_whole_push(self):
        docs = self.commit("README.md", "AGENTS.md", "ROADMAP.md", "docs/note.md", "docs/sub/README.md")
        self.check(True)
        code = self.commit("src/main.rs")
        self.commit("README.md")
        self.check(False, BASE=docs)
        self.check(True, BASE=code)

    def test_merge_requires_both_event_parents_in_order(self):
        submitted = self.commit("docs/guide.md")
        self.git("checkout", "-q", self.base)
        # Both parent-to-merge diffs are documentation changes.
        self.base = self.commit("ROADMAP.md")
        self.git("merge", "--no-ff", "-qm", "Merge", submitted)
        self.check(True, GITHUB_EVENT_NAME="pull_request", SUBMITTED=submitted)
        self.check(False, GITHUB_EVENT_NAME="pull_request", SUBMITTED="")
        self.check(False, GITHUB_EVENT_NAME="pull_request", BASE=submitted, SUBMITTED=self.base)

    def test_unknown_or_empty_comparison(self):
        self.commit()
        self.check(False)
        head = self.commit("README.md")
        for base in ("", "0" * 40, self.base[:8], head):
            with self.subTest(base=base):
                self.check(False, BASE=base)
        self.check(False, GITHUB_SHA=self.base)
        self.check(False, GITHUB_EVENT_NAME="other")
        self.git("checkout", "-q", self.base)
        self.commit("ROADMAP.md")
        self.check(False, BASE=head)

    def test_contract_and_unlisted_paths(self):
        base = self.base
        for name in ("docs/m1-contract.md", "docs/data.json", "other/README.md", "AGENTS.md/tool.py",
                     ".keelume/keelume.toml", ".github/workflows/foundation.yml", "LICENSE"):
            with self.subTest(path=name):
                head = self.commit(name, "README.md")
                self.check(False, BASE=base)
                base = head

    def test_new_paths_that_need_a_native_checkout(self):
        # Exercise Git names directly without checking them out on this host.
        base = self.commit("docs/recovery.md")
        blob = self.git("rev-parse", "HEAD:README.md")
        for name in ("docs/M1-Contract.md", "docs/con.md", "docs/LPT1/note.md", "docs/file:note.md",
                     "docs/trailing./note.md", "docs/Recovery.md", "docs/" + "section/" * 25 + "note.md"):
            with self.subTest(path=name):
                self.git("read-tree", base)
                self.git("update-index", "--add", "--cacheinfo", "100644", blob, name)
                self.commit()
                self.check(False, BASE=base)

    def test_binary_markdown(self):
        (self.repo / "README.md").write_bytes(b"binary\x00data")
        self.git("add", "README.md")
        self.commit()
        self.check(False)

    def test_renames_and_non_regular_entries(self):
        self.git("mv", "README.md", "docs/guide.md")
        docs = self.commit()
        self.check(True)
        self.git("mv", "src/main.rs", "docs/code.md")
        base = self.commit()
        self.check(False, BASE=docs)
        blob = self.git("rev-parse", "HEAD:docs/guide.md")
        for mode, oid in (("100755", blob), ("120000", blob), ("160000", base)):
            with self.subTest(mode=mode):
                self.git("update-index", "--add", "--cacheinfo", mode, oid, f"docs/{mode}.md")
                head = self.commit()
                self.check(False, BASE=base)
                base = head


if __name__ == "__main__":
    isolate_git("git")
    unittest.main()
