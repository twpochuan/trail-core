"""Exercise native toolchain and source selection, versioning and publication offline."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import native_candidate as receiver

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import github_release as github
import package_candidate as candidate
import release_version as versions


SOURCE = "a" * 40
OLDER = "b" * 40
TAG = "v1.2.3"


class ReleaseCases(unittest.TestCase):
    def test_candidate_uses_the_snapshot_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory)
            (checkout / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "1.90.1"\n', encoding="utf-8")
            compiler = "release: 1.90.1"

            def probe(command, cwd, *, env, **options):
                self.assertEqual(cwd, checkout)
                self.assertEqual(options.get("encoding"), "utf-8")
                self.assertEqual(env["RUSTUP_TOOLCHAIN"], "1.90.1")
                if command == ["rustup", "which", "rustc"]:
                    return "/selected/rustc"
                self.assertEqual(command, ["/selected/rustc", "-vV"])
                return compiler

            with (patch.dict(os.environ, RUSTUP_TOOLCHAIN="stable", RUSTC="other", CARGO_BUILD_RUSTC="other",
                             RUSTC_WRAPPER="other", RUSTC_WORKSPACE_WRAPPER="other"),
                  patch.object(candidate.subprocess, "check_output", probe)):
                env, actual, cargo = candidate.build_toolchain(checkout)
                self.assertEqual(env["RUSTC"], "/selected/rustc")
                self.assertEqual(env["RUSTC_WRAPPER"], "")
                self.assertEqual(env["RUSTC_WORKSPACE_WRAPPER"], "")
                self.assertEqual(cargo, ["rustup", "run", "1.90.1", "cargo"])
                self.assertNotIn("CARGO_BUILD_RUSTC", env)
                self.assertEqual(actual, compiler)
                compiler = "release: 1.90.10"
                with self.assertRaisesRegex(ValueError, "rust-toolchain.toml"):
                    candidate.build_toolchain(checkout)

    def test_receiver_rejects_wrong_compiler_before_unpacking(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.tar"
            (root / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "1.90.1"\n', encoding="utf-8")
            (root / "Cargo.lock").touch()
            (root / "LICENSE").touch()
            with tarfile.open(source, "w", pax_headers={"comment": SOURCE}) as snapshot:
                for name in ("Cargo.lock", "rust-toolchain.toml", "LICENSE"):
                    snapshot.add(root / name, arcname=name)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "source": {"commit": SOURCE, "archive_sha256": candidate.digest(source),
                           "lockfile_sha256": candidate.digest(root / "Cargo.lock")},
                "builder": {"rustc": "release: 1.90.10"},
            }), encoding="utf-8")
            # A compiler mismatch must be rejected before the receiver needs the binary archive.
            args = SimpleNamespace(manifest=manifest, source_archive=source, source_commit=SOURCE)
            with self.assertRaisesRegex(ValueError, "Manifest compiler differs"):
                receiver.receive(args, root)

    def test_hosted_version_requires_one_full_foundation_attempt(self):
        run = dict(id=42, run_attempt=2, event="push", head_branch="main", head_sha=SOURCE,
                   status="completed", conclusion="success")
        names = ["Quality", "CrateLens"] + [f"Native tests ({target})" for target in candidate.TARGETS]
        self.assertCountEqual(versions.FOUNDATION_JOBS, names)
        jobs = [dict(name=name, run_id=42, run_attempt=2, head_sha=SOURCE, conclusion="success")
                for name in names]
        advisory = dict(jobs[0], name="Commitment evidence (advisory)")
        docs = [jobs[0]] + [dict(job, conclusion="skipped") for job in jobs[1:] + [advisory]]

        def select(runs, results, total=None):
            output.side_effect = [json.dumps({"workflow_runs": runs}),
                                  json.dumps({"jobs": results, "total_count": len(results) if total is None else total}),
                                  "[[]]", '[package]\nversion = "0.1.0"', ""]
            versions.main()

        with (tempfile.TemporaryDirectory() as directory, redirect_stderr(None), redirect_stdout(None),
              patch.dict(os.environ, GH_REPO="owner/repo", GITHUB_OUTPUT=f"{directory}/outputs"),
              patch.object(sys, "argv", ["release_version.py", SOURCE, "patch", "--require-foundation"]),
              patch.object(versions, "output") as output):
            path = Path(directory) / "outputs"
            for reason, runs, results in [
                ("no run", [], []),
                ("latest failed", [dict(run, conclusion="failure"), run], jobs),
                ("PR", [dict(run, event="pull_request")], jobs),
                ("other branch", [dict(run, head_branch="other")], jobs),
                ("other commit", [dict(run, head_sha=OLDER)], jobs),
                ("invalid attempt", [dict(run, run_attempt=None)], jobs),
                ("docs only", [run], docs),
                ("duplicate", [run], jobs + [jobs[0]]),
                ("cancelled", [run], [dict(jobs[0], conclusion="cancelled"), *jobs[1:]]),
                ("other run", [run], [dict(jobs[0], run_id=41), *jobs[1:]]),
                ("partial retry", [run], [dict(jobs[0], run_attempt=1), *jobs[1:]]),
                ("other job SHA", [run], [dict(jobs[0], head_sha=OLDER), *jobs[1:]]),
            ]:
                with self.subTest(reason=reason), self.assertRaisesRegex(SystemExit, "^1$"):
                    select(runs, results)
            for missing in jobs:
                with self.subTest(missing=missing["name"]), self.assertRaisesRegex(SystemExit, "^1$"):
                    select([run], [job for job in jobs if job != missing] + [advisory])
            with self.assertRaisesRegex(SystemExit, "^1$"):
                select([run], jobs, total=7)
            with patch.object(sys, "argv", ["release_version.py", SOURCE, "patch"]):
                with self.assertRaisesRegex(SystemExit, "^1$"):
                    select([run], docs)
            self.assertFalse(path.exists())

            select([run], jobs)
            select([run], jobs + [dict(advisory, conclusion="failure")])
            self.assertEqual(path.read_text(), f"source_commit={SOURCE}\nversion=v0.1.0\n" * 2)
            output.assert_any_call("gh", "api", "repos/owner/repo/actions/workflows/foundation.yml/runs"
                                   f"?branch=main&event=push&head_sha={SOURCE}&per_page=1")
            output.assert_any_call("gh", "api", "repos/owner/repo/actions/runs/42/attempts/2/jobs?per_page=100")

    def test_local_preview_checks_foundation_only_on_request(self):
        args = ["release_version.py", SOURCE, "patch"]
        with (patch.dict(os.environ, {"GH_REPO": "owner/repo"}, clear=True),
              patch.object(sys, "argv", args), patch.object(versions, "output") as output,
              patch("builtins.print") as write, redirect_stderr(None)):
            output.side_effect = ["[[]]", '[package]\nversion = "0.1.0"', ""]
            versions.main()
            write.assert_called_once_with("v0.1.0")

            args.append("--require-foundation")
            output.side_effect = ['{"workflow_runs": []}']
            with self.assertRaisesRegex(SystemExit, "^1$"):
                versions.main()

    def test_select_version(self):
        stable = {"tag_name": TAG, "draft": False, "prerelease": False}
        releases = [stable, dict(stable, tag_name="v2.0.0", prerelease=True)]
        with patch.object(versions, "output") as output, patch.object(versions, "subprocess") as git:
            output.side_effect = ['[package]\nversion = "0.1.0"', ""]
            self.assertEqual(versions.release_version(SOURCE, "patch", []), "v0.1.0")
            git.run.return_value.returncode = 0
            for bump, tag in [("patch", "v1.2.4"), ("minor", "v1.3.0"), ("major", "v2.0.0")]:
                output.side_effect = [OLDER, ""]
                self.assertEqual(versions.release_version(SOURCE, bump, [stable]), tag)
            output.side_effect = [SOURCE]
            self.assertEqual(versions.release_version(SOURCE, "patch", releases), TAG)
            output.side_effect = [OLDER, "v1.2.4", OLDER]
            with self.assertRaisesRegex(ValueError, "existing tag"):
                versions.release_version(SOURCE, "patch", releases)

    def test_create_resume_and_replay_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            sums = []
            for name in github.ASSETS[:-1]:
                (folder / name).write_bytes(name.encode())
                sums.append(f"{hashlib.sha256(name.encode()).hexdigest()}  {name}\n")
            (folder / "SHA256SUMS").write_bytes("".join(sums).encode())
            assets = [{"name": name, "state": "uploaded",
                       "digest": "sha256:" + hashlib.sha256((folder / name).read_bytes()).hexdigest()}
                      for name in github.ASSETS]
            draft = {"id": 1, "target_commitish": SOURCE, "draft": True, "prerelease": False,
                     "body": f"Native trail binaries built from `{SOURCE}` by the native release workflow.",
                     "assets": assets[:-1]}
            published = dict(draft, draft=False, assets=assets, html_url="https://example.org/release")
            with (patch("builtins.print"), patch.object(github, "subprocess") as gh,
                  patch.object(github, "api") as api, patch.object(github, "tag_target", return_value=None) as target,
                  patch.object(github, "existing_release", return_value=None) as existing):
                api.side_effect = [dict(draft, assets=[]), dict(draft, assets=assets), {}, published]
                github.publish(TAG, SOURCE, folder)
                api.assert_any_call("releases", "--method", "POST", "-f", f"tag_name={TAG}", "-f",
                                    f"target_commitish={SOURCE}", "-f", f"name={TAG}", "-f",
                                    f"body={draft['body']}", "-F", "draft=true")
                gh.run.assert_called_once_with(
                    ["gh", "release", "upload", TAG, *(folder / name for name in github.ASSETS), "--clobber"],
                    check=True)
                api.assert_called_with("releases/1", "--method", "PATCH", "-F", "draft=false")

                gh.run.reset_mock()
                api.reset_mock()
                existing.return_value = draft
                api.side_effect = [dict(draft, assets=assets), {}, published]
                github.publish(TAG, SOURCE, folder)
                gh.run.assert_called_once_with(
                    ["gh", "release", "upload", TAG, folder / "SHA256SUMS", "--clobber"], check=True)
                api.assert_any_call("git/refs", "--method", "POST", "-f", f"ref=refs/tags/{TAG}", "-f", f"sha={SOURCE}")
                api.assert_called_with("releases/1", "--method", "PATCH", "-F", "draft=false")

                gh.run.reset_mock()
                api.reset_mock()
                existing.return_value = published
                target.return_value = SOURCE
                github.publish(TAG, SOURCE, folder)
                target.return_value = OLDER
                with self.assertRaisesRegex(SystemExit, "different object"):
                    github.publish(TAG, SOURCE, folder)
                gh.run.assert_not_called()
                api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
