# Native candidates

## Hosted candidates and releases

Open **Actions > Native candidates and releases > Run workflow**. Select `main` and enter the full SHA of a commit on `main`. The latest Foundation push run for that SHA must have succeeded with Quality, CrateLens and all four native jobs each passing once in the same attempt. Keelume remains advisory.

[Documentation-only runs](../README.md#contributor-checks) with skipped jobs do not qualify. Select the most recent fully tested commit containing the intended changes. If a partial retry left an incomplete set of jobs for a full run, use **Re-run all jobs** on that Foundation run.

The first supported four-platform commit is `ac696fc5fa935540c5b501ea285f0b9ea913f8c1`. Earlier packagers use a different command interface. Leave `publish` off for a candidate. Each native runner builds the locked source and packages the executable with [LICENSE](../LICENSE). Rust compilation remaps build paths. The receiving check extracts the archive to a fresh directory, moves it, then exercises the delivered binary against a fresh store.

| Native runner | Target and archive |
|---|---|
| macOS 15, Apple Silicon only | `trail-aarch64-apple-darwin.tar.gz` |
| Ubuntu 24.04, x86-64 GNU | `trail-x86_64-unknown-linux-gnu.tar.gz` |
| Ubuntu 24.04, ARM64 GNU | `trail-aarch64-unknown-linux-gnu.tar.gz` |
| Windows Server 2022, x64 MSVC | `trail-x86_64-pc-windows-msvc.zip` |

Download the combined `trail-candidate-<version>-<commit>` artifact. Each `manifest-<target>.json` records the source tree, lockfile, build tools and binary digest for one platform. The manifests stay with the candidate. `SHA256SUMS` covers the four archives published with it. Verify with `sha256sum --check SHA256SUMS` on Linux or `shasum -a 256 -c SHA256SUMS` on macOS. On Windows compare `Get-FileHash -Algorithm SHA256` with the entry for the selected archive. Each binary includes SQLite. Git handoffs also need a Git executable that accepts `--no-lazy-fetch`.

**Version selection.** The first stable version uses the root Cargo package version of the selected commit, currently `v0.1.0`. Subsequent versions start at the highest published stable release. Select `patch` (default), `minor` or `major`. From `v0.1.0` those choices yield `v0.1.1`, `v0.2.0` and `v1.0.0`. A candidate run previews the version calculated at dispatch time. Multiple candidates can preview the same version and their commit SHAs distinguish them. Package and wire-format declarations keep their own versioning.

**Publication.** When ready to release, dispatch from `main` with `publish: true`. The workflow resolves the version for that run, rebuilds the selected commit, and collects the four smoke-tested archives and their checksums. The publish job verifies the assets on a draft before making the Release available. A rerun of the publish job can resume the same draft using that run's artifacts. Downloads follow the repository's visibility. [Manual workflow](../.github/workflows/native-candidates.yml)

## Check a source before dispatch

To check a proposed main commit without starting a build, use a current checkout with full history and release tags, Python 3.11 or later, and `gh` authenticated for read access to Actions and releases. Set `SOURCE_COMMIT` to the full SHA. Run from the repository root.

```sh
GH_REPO=twpochuan/trail-core python3 -B tools/release_version.py "$SOURCE_COMMIT" patch --require-foundation
```

The command checks the latest Foundation push for that SHA and previews the version without reserving a tag. If the run [only checked documentation](keelume.md#how-evidence-travels), the command exits with an error. Choose a fully tested SHA and confirm it contains the changes you want to ship. The hosted workflow also checks the dispatch branch, main ancestry and the first supported packaging commit.

## Reproduce a native candidate

From a clean checkout of the full source commit, run the packager on the matching native host. Use rustup and Python 3.11 or later (older Python versions need `tomli`). Check Git with `git --no-lazy-fetch --version`. If the default Git lacks this option, pass `--git /path/to/git` to select a compatible executable.

The packager selects Cargo and rustc from the source snapshot's `rust-toolchain.toml`, overriding inherited compiler settings and disabling compiler wrappers. It checks the Rust version before building and records the same compiler in the manifest.

Select a fresh output directory outside the checkout. The receiver checks the manifest's Rust version against the archived source before running the relocated binary. The smoke test imports an event packet, reads a pinned revision and publishes a ref using compare-and-swap.

```sh
python3 tools/package_candidate.py --source . --commit <full-commit-sha> --out <output-directory>
```

`--offline` applies only to Cargo. For a fully offline build, first install the exact toolchain named in `rust-toolchain.toml` with rustup and cache the locked dependencies with `cargo fetch --locked`.

The earlier macOS-only M2 acceptance and archive hashes remain available in the [historical candidate record](https://github.com/twpochuan/trail-core/blob/bee4fb6a9a02c9dc596aa949d46f48fd63fb1e90/docs/native-candidate.md). [Recorded Git handoff](git-handoff.md)
