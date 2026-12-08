# Maintained Keelume architecture checker

QuestionTrail maintains a copy of the architecture checker from Keelume commit `e449601d7fd713a297a303f8407d3c2556ebc8ba`. The original repository path is `tools/architecture/`. [Original SHA-256 digests](provenance.json)

The Rust compiler driver, graph and declaration evaluator, and the 36 upstream policy tests were copied byte for byte. The ownership projection keeps the upstream logic and imports its helpers from `facts.mjs`. The local diagnostic lists missing and extra module names when the inventory differs. QuestionTrail supplies absolute target and manifest paths when it calls the projection.

The standalone fact reader retains the complete upstream `definitionOrigins`, `decodeFacts` and `verifyLiveFacts` functions together with their hash, validation and target-key helpers. The SHA-256 of that extracted block is recorded alongside the original complete runner digest. Fresh output directories in this tool have no shared Keelume retention lifecycle. The standalone entry point reads each original once and calls the same live verification function.

At adoption, the original Keelume tool and this copy decoded 15 retained compiler fact files identically, projected the same three lexical owner graphs and produced the same three policy verdicts. These captures include the clean QuestionTrail candidate, an acyclic disallowed dependency and a dependency cycle. Both readers rejected twelve damaged capture files with a schema, count or compiler completion marker removed.

When updating the checker, record the new upstream commit and input digests. Compare both implementations on retained originals and malformed controls. Confirm that the pinned rustc still reports every expected configuration, origin and module. Then run the complete policy tests and compile the positive and negative QuestionTrail cases in both profiles.
