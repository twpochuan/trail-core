# Native candidate

The macOS arm64 candidate contains one executable named `trail`. Its Rust source is the accepted Git handoff commit `636074b66ca7615f91896e64cf5c8367aec099c9`. The packaging script and platform settings were committed separately after verification. The source commit and the packaging script digest identify both inputs.

| Platform | Evidence for this candidate |
|---|---|
| macOS arm64, `aarch64-apple-darwin` | Built locally on macOS 15.6.1. Verified as a Mach-O arm64 executable. A newly unpacked copy completed the exchange, ref race and historical Git handoff. |
| Linux x86-64, `x86_64-unknown-linux-gnu` | Manual Ubuntu 24.04 runner configuration retained. Native artifact and receiving-side verification deferred. |
| Windows x64, `x86_64-pc-windows-msvc` | Manual Windows Server 2022 runner configuration retained. Native artifact and receiving-side verification deferred. |

## Package identity

| Input or artifact | SHA-256 | Bytes |
|---|---|---:|
| `trail-aarch64-apple-darwin.tar.gz` | `0004e38d34c35f05987eaa43fc8b984fbe5b0d1dbd05c132a0c803dd1cfdc9b4` | 1,349,774 |
| Unpacked `trail` | `e1bea6b0751686fb687eb2449afb0c9a369127dc38b7a4f3c42e9c430ee9bd43` | 2,926,144 |
| Ordinary Git source archive | `bfbc097c1383005f51e3f9ebd380d47e76798c89d5af73ea60e118d9360871f0` | |
| `Cargo.lock` | `a96c169dbe513ccf66ddb048fe8443397e1c97525c59f53bd4b3392da7493dc9` | |

The adjacent `manifest.json` also records the Git tree, packaging script digest, Rust and Cargo versions, and the selected Git capability. The compiler remaps machine-specific source paths for the native artifact. SQLite C is compiled into the binary. The only dynamic dependency observed with `otool -L` was `/usr/lib/libSystem.B.dylib`.

## Receiving and reproducing

Extract the archive in a fresh directory and run `./trail --help`. Store operations use the standalone executable. Git commands need a Git executable that accepts `--no-lazy-fetch`. Set `TRAIL_GIT` or pass `--git` to select it. The observed receiving check used Git 2.46.0.

To verify the delivered archive, run the following from a checkout containing the packaging tools and this project's full ordinary history. Set `PACKAGE` to the directory containing the archive and manifest, and `GIT` to the selected capable Git executable.

```sh
source_commit=636074b66ca7615f91896e64cf5c8367aec099c9
work=$(mktemp -d)
"$GIT" --no-lazy-fetch --no-replace-objects archive --format=tar "$source_commit" > "$work/source.tar"
python3 tests/native_candidate.py --group all --source-commit "$source_commit" \
  --source-archive "$work/source.tar" --archive "$PACKAGE/trail-aarch64-apple-darwin.tar.gz" \
  --manifest "$PACKAGE/manifest.json" --repo . --git "$GIT"
```

The receiving procedure unpacks the archive, verifies its bytes and places only the selected Git on the child command path. It exchanges immutable events, runs two independent writers against one ref generation, reopens the authority and replays the winning receipt. It compares the retrieved historical decision, review and passage against the independent packet reader. The original 318-byte passage had SHA-256 `05395eaf32744068a6eba4d541788a6fcd48ff64cd64b3d30b2a21128a97843a`. [Observed handoff](git-handoff.md)

For a fresh local build, use a separate clean source checkout at the full commit above. Run `python3 tools/package_candidate.py --source "$SOURCE" --commit "$source_commit" --git "$GIT" --out "$work/rebuilt"` from the checkout containing the packaging tools. Add `--offline` when Cargo already has the locked dependencies. Inspect the manifest produced by that build.

## Future native hosts

The [optional native build workflow](../.github/workflows/native-candidates.yml) accepts a full product commit on manual dispatch. Each runner checks that commit and its native Rust host, then builds the locked source and stages a target-named archive. These jobs can run independently of product pull requests and private project records. A future qualification requires running the unpacked binary and comparing its exchange, ref and Git handoff results on that host.
