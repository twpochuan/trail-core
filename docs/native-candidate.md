# Native candidate

The local M2 maintenance candidate contains one macOS arm64 executable named `trail`, built from commit `1b0ab96eda4a09324b95d55bc3cfa36e5a73630a`. The following table records its original verification. Current hosted builds use the [three-platform procedure](#hosted-candidates-and-releases).

| Platform | Evidence for this candidate |
|---|---|
| macOS arm64, `aarch64-apple-darwin` | Built locally on macOS 15.6.1. Verified as a Mach-O arm64 executable. A newly unpacked copy completed the exchange, ref race and historical Git handoff. |
| Linux x86-64, `x86_64-unknown-linux-gnu` | Manual Ubuntu 24.04 runner configuration retained. Native artifact and receiving-side verification deferred. |
| Windows x64, `x86_64-pc-windows-msvc` | Manual Windows Server 2022 runner configuration retained. Native artifact and receiving-side verification deferred. |

## Package identity

| Input or artifact | SHA-256 | Bytes |
|---|---|---:|
| `trail-aarch64-apple-darwin.tar.gz` | `004c288cfc70e4b36f3713c28602371edf25cc30635ee0889059c818a0e756f5` | 1,349,319 |
| Unpacked `trail` | `82ddaae38672b0ca763fcf401dbfe6c67f00422073f3f3ccfaad114035f43993` | 2,926,704 |
| Ordinary Git source archive | `5be7b77685b871111ca57cea928f493a39b715d2491287380afb13373f86c1b0` | |
| `Cargo.lock` | `a96c169dbe513ccf66ddb048fe8443397e1c97525c59f53bd4b3392da7493dc9` | |

The adjacent `manifest.json` also records the Git tree, packaging script digest, Rust and Cargo versions, and the selected Git capability. The compiler remaps machine-specific source paths for the native artifact. SQLite C is compiled into the binary. The only dynamic dependency observed with `otool -L` was `/usr/lib/libSystem.B.dylib`.

The original M2 acceptance covered the archive built from `636074b66ca7615f91896e64cf5c8367aec099c9`, with SHA-256 `0004e38d34c35f05987eaa43fc8b984fbe5b0d1dbd05c132a0c803dd1cfdc9b4`. That archive is retained separately. The table above records the subsequent local maintenance build and its receiving checks.

## Receiving and reproducing

Extract the archive in a fresh directory and run `./trail --help`. Store operations use the standalone executable. Git commands need a Git executable that accepts `--no-lazy-fetch`. Set `TRAIL_GIT` or pass `--git` to select it. The observed receiving check used Git 2.46.0.

To verify the delivered archive, run the following from a checkout containing the packaging tools and this project's full ordinary history. Set `PACKAGE` to the directory containing the archive and manifest, and `GIT` to the selected capable Git executable.

```sh
source_commit=1b0ab96eda4a09324b95d55bc3cfa36e5a73630a
work=$(mktemp -d)
"$GIT" --no-lazy-fetch --no-replace-objects archive --format=tar "$source_commit" > "$work/source.tar"
python3 tests/native_candidate.py --group all --source-commit "$source_commit" \
  --source-archive "$work/source.tar" --archive "$PACKAGE/trail-aarch64-apple-darwin.tar.gz" \
  --manifest "$PACKAGE/manifest.json" --repo . --git "$GIT"
```

The receiving procedure unpacks the archive, verifies its bytes and places only the selected Git on the child command path. It exchanges immutable events, runs two independent writers against one ref generation, reopens the authority and replays the winning receipt. It compares the retrieved historical decision, review and passage against the independent packet reader. The original 318-byte passage had SHA-256 `05395eaf32744068a6eba4d541788a6fcd48ff64cd64b3d30b2a21128a97843a`. [Observed handoff](git-handoff.md)

For a fresh local build, use a separate clean source checkout at the full commit above. Run `python3 tools/package_candidate.py --source "$SOURCE" --commit "$source_commit" --git "$GIT" --out "$work/rebuilt"` from the checkout containing the packaging tools. Add `--offline` when Cargo already has the locked dependencies. Inspect the manifest produced by that build.

## Hosted candidates and releases

Open **Actions → Native candidates and releases → Run workflow**. Select the `main` branch and enter the full SHA of a commit on `main` whose Foundation push run succeeded. The default `publish: false` produces candidates. Each native runner builds the locked source, extracts its own archive, runs `trail --help`, and initializes a fresh SQLite store. The combined Actions artifact is named `trail-candidate-<version>-<commit>` and contains:

| Runner | Archive |
|---|---|
| macOS 15 arm64 | `trail-aarch64-apple-darwin.tar.gz` |
| Ubuntu 24.04 x86-64 | `trail-x86_64-unknown-linux-gnu.tar.gz` |
| Windows Server 2022 x64 | `trail-x86_64-pc-windows-msvc.zip` |

The fourth file, `SHA256SUMS`, lists the digest of each archive. Extract the combined artifact and run `sha256sum --check SHA256SUMS` on Linux or `shasum -a 256 -c SHA256SUMS` on macOS. On Windows, compare `Get-FileHash -Algorithm SHA256` for the selected archive with its entry.

**Version selection.** The first stable version uses the root Cargo package version of the selected commit, currently `v0.1.0`. Subsequent versions start at the highest published stable release. Select `patch` (default), `minor` or `major`. From `v0.1.0` those choices yield `v0.1.1`, `v0.2.0` and `v1.0.0`. A candidate run previews the version calculated at dispatch time. Multiple candidates can preview the same version and their commit SHAs distinguish them. Package and wire-format declarations keep their own versioning.

**Publication.** When ready to release, dispatch from `main` with `publish: true`. The workflow resolves the version for that run, rebuilds the selected commit, and collects the three smoke-tested archives and their checksums. The publish job verifies the assets on a draft before making the Release available. A rerun of the publish job can resume the same draft using that run's artifacts. Downloads follow the repository's visibility. [Manual workflow](../.github/workflows/native-candidates.yml)
