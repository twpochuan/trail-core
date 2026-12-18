# Repository language

Use English for all repository development content, including file and directory names, identifiers, code comments, documentation, examples, fixtures, and commit messages.

Preserve user-authored content in its original language when storing, reading, or exporting it. Keep protocol identifiers, status codes, and error codes independent of the display language.

Use Git pull requests for development and GitHub Actions for verification. Keep product history, CI and release artifacts self-contained.

# Changes to shipped behavior

Use the [M1–M3 inventory](docs/commitment-coverage.md) and [handoff procedure](docs/keelume.md). Identify affected promises, evidence for the actual tested commit, and any removed, weakened or replaced safeguard. Explain changes to fixtures, assertions, test selection or policy even if the names still pass.

Keep the original native and CrateLens results separate from the advisory Keelume comparison. A fresh reviewer and the designated design and code reviewer independently check the full change and any subsequent revisions before merge.
