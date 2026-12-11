# Nex Roadmap

This roadmap tracks delivery against the v0 scope in [spec.md](./spec.md). It favors completing and measuring the existing product before considering features outside v0.

## Current status

The v0 core is implemented: local indexing, incremental sync, SQLite FTS5 ranked search, Markdown link tracking, and the `index`, `search`, and `status` CLI commands. The current suite has 11 passing tests. The repository has no benchmark files yet, so the performance targets below are goals, not verified results.

## Next milestone: verify v0 readiness

### P0 — Add a reproducible performance benchmark

- [ ] Generate a deterministic corpus of 1,000 documents containing approximately 2–5 MB of text.
- [ ] Measure cold indexing, a warm no-op re-index, and representative search latency; report commands and results so they can be repeated.
- [ ] Compare results with the spec targets: cold index under 2.0 seconds, warm no-op under 150 ms, and search under 25 ms.
- [ ] If a target is missed, profile the measured bottleneck and make only evidence-backed changes.

**Done when:** benchmark results are repeatable and the targets are met, or any misses have a documented cause and follow-up.

### P0 — Close remaining v0 acceptance-test gaps

- [ ] Add an integration test proving a forward link resolves after its target is indexed in a later run.
- [ ] Verify the warm no-op path avoids file reads or hashing, not only database writes.
- [ ] Check the v0 acceptance matrix in [spec.md](./spec.md) against the test suite and add focused tests only for uncovered behavior.

**Done when:** each specified v0 acceptance criterion has an explicit test or benchmark result.

### P1 — Validate against a real, user-selected corpus

- [ ] Run indexing and search on a representative local corpus without adding personal documents to the repository.
- [ ] Record cold/warm timings and review whether the top results match expected relevance for a small set of real queries.
- [ ] Tune ranking only if those measurements show a concrete problem.

**Done when:** real-corpus behavior and any known limitations are recorded, with no corpus-specific data committed.

### P1 — Complete release-readiness checks

- [ ] Verify installation and the documented CLI quick start in a clean Python 3.14+ environment with SQLite FTS5 available.
- [ ] Confirm the CLI exit codes, JSON output, and database-path precedence match the documented contract.
- [ ] Update user-facing documentation if verification reveals a mismatch.

**Done when:** the documented install-to-search workflow succeeds in a clean environment.

## Later, only if justified

Revisit features outside v0 only after the readiness milestone and based on user needs. Semantic/vector search, background watchers, cloud sync, web/GUI interfaces, and graph-authority ranking remain explicit v0 non-goals; they are not prerequisites for this roadmap.
