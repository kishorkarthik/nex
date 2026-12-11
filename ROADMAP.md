# Nex Roadmap

This roadmap tracks delivery against the v0 scope in [spec.md](./spec.md). The immediate focus is iterating on the product; performance benchmarking is intentionally deferred until its behavior and feature set are ready to evaluate.

## Current status

The v0 core is implemented: local indexing, incremental sync, SQLite FTS5 ranked search, Markdown link tracking, and the `index`, `search`, and `status` CLI commands. The current suite has 11 passing tests. The repository has no benchmark files yet, so the performance targets below are goals, not verified results.

## Next milestone: product iteration

### P0 — Improve the product through use

- [ ] Identify the next improvements through hands-on use and user feedback; do not assume benchmark work is the next feature.
- [ ] Deliver chosen improvements in small, end-to-end slices, with focused tests and documentation updates where behavior changes.
- [ ] Revisit and reprioritize this roadmap as product needs become clearer, keeping v0 non-goals out of scope unless that scope is deliberately reconsidered.

**Done when:** the user considers the current product behavior and feature set ready for performance evaluation.

### P1 — Close remaining v0 acceptance-test gaps

- [ ] Add an integration test proving a forward link resolves after its target is indexed in a later run.
- [ ] Verify the warm no-op path avoids file reads or hashing, not only database writes.
- [ ] Check the v0 acceptance matrix in [spec.md](./spec.md) as relevant behavior is iterated on, adding focused tests for uncovered behavior.

**Done when:** specified functional acceptance criteria have explicit test coverage.

## Later milestone: benchmark and validate

Benchmarking begins after the product-iteration milestone, not as a prerequisite for it.

### P2 — Measure performance and retrieval quality

- [ ] Generate a deterministic corpus of 1,000 documents containing approximately 2–5 MB of text.
- [ ] Measure cold indexing, a warm no-op re-index, and representative search latency; report commands and results so they can be repeated.
- [ ] Compare results with the spec targets: cold index under 2.0 seconds, warm no-op under 150 ms, and search under 25 ms.
- [ ] Run indexing and search on a representative local corpus without adding personal documents to the repository; review result quality for a small set of expected queries.
- [ ] Profile and tune only if measurements show a concrete problem.

**Done when:** benchmark results are repeatable, target misses and their causes are documented, and real-corpus behavior has been reviewed.

### P2 — Complete release-readiness checks

- [ ] Verify installation and the documented CLI quick start in a clean Python 3.14+ environment with SQLite FTS5 available.
- [ ] Confirm the CLI exit codes, JSON output, and database-path precedence match the documented contract.
- [ ] Update user-facing documentation if verification reveals a mismatch.

**Done when:** the documented install-to-search workflow succeeds in a clean environment.

## Later, only if justified

Revisit features outside v0 only after the readiness milestones and based on user needs. Semantic/vector search, background watchers, cloud sync, web/GUI interfaces, and graph-authority ranking remain explicit v0 non-goals; they are not prerequisites for this roadmap.
