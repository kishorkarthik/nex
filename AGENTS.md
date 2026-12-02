# AGENTS.md

Instructions for AI coding agents working on `nex`. 

- Before starting any work, read `~/projects/agent-scripts/AGENTS.md` and follow its instructions. 
- If the file is unavailable, report that rather than assuming its contents. 
- Read `spec.md` before making architectural or schema changes.

---

## 1. Engineering Philosophy & Guardrails

- **First-principles abstraction:** Keep the core primitives minimal (`roots`, `documents`, `docs_fts`, `links`). Do not add service layers, abstract base classes, ORMs, or plugin frameworks.
- **Simple primitives, high leverage:** Keep parsing/sanitization pure and decoupled from disk/DB side effects.
- **Empiricism over hype:** Measure cold index throughput, warm no-op latency, search latency, and ranking quality against real fixtures before tuning weights or adding complexity.
- **Pragmatic shippability:** Build in vertical slices (1: end-to-end lexical search → 2: link graph & hardening → 3: benchmark & tuning). Do not pull v1+ features into v0.

### Hard Constraints (Do Not Violate)
- **Zero third-party runtime dependencies:** Python `>=3.14` standard library and built-in `sqlite3` (FTS5) only (`dependencies = []` in `pyproject.toml`). Keep `pytest` strictly in `[dependency-groups] dev`. Do **not** introduce runtime packages such as `click`, `typer`, `rich`, `pydantic`, `pyyaml`, `watchdog`, or embedding libraries.
- **Respect v0 non-goals:** No vector/semantic search, no background file watchers/daemons, no cloud sync, no web/GUI, and no PageRank/graph authority tuning.
- **Do not turn `nex` into `ripgrep`:** `nex` targets ranked document/knowledge retrieval (`title > rel_path > body`). Exact regex/symbol line-grep belongs to `rg`.

---

## 2. Repository Structure & Module Boundaries

Keep the 5-module layout in `src/nex/` strict:

```text
src/nex/
├── db.py       # DB path resolution, SQLite pragmas, FTS5 check, schema init
├── parse.py    # PURE FUNCTIONS ONLY: decode, binary sniff, title, links, safe query
├── index.py    # scandir walk, stat/SHA-256 diff, SQLite upsert/prune, link resolution
├── search.py   # BM25 ranked search, filters, snippet fallback
└── cli.py      # thin argparse shell, TTY/plain/--json formatting, exit codes
```

### Boundary Rules
- **`parse.py` must stay pure:** Zero `os`, `pathlib` file reads, or `sqlite3` imports/calls. It operates only on `bytes` / `str` inputs so it stays trivially unit-testable.
- **`cli.py` stays thin:** No SQL queries or filesystem walks in `cli.py`. Call `index.py` / `search.py` / `db.py` and handle formatting + exit codes (`0` ok, `1` runtime/I/O error, `2` usage or `--raw` FTS5 syntax error).
- **DB path precedence:** `--db` flag > `NEX_DB` env var > `$XDG_DATA_HOME/nex/nex.db` > `~/.local/share/nex/nex.db`.

---

## 3. Critical SQLite & FTS5 Invariants

Agents frequently break these details—preserve them exactly:

1. **Single-copy `body` via content-bearing FTS5:**
   - `docs_fts` is a normal (content-bearing) FTS5 table storing `(title, rel_path, body)` with `docs_fts.rowid == documents.id`.
   - `documents` stores metadata **only** (never add a `body` column to `documents`).
   - Do **not** switch `docs_fts` to `content=''` (contentless FTS5 breaks `snippet()`).
2. **Trigger-enforced FTS5 delete sync:**
   - `trg_documents_ad` (`AFTER DELETE ON documents`) runs `DELETE FROM docs_fts WHERE rowid = OLD.id;`. Never rely on Python callers alone to clean FTS5 rows on delete or root cascade.
3. **Pragmas on every connection:**
   - Always execute `foreign_keys = ON`, `journal_mode = WAL`, `synchronous = NORMAL`, `busy_timeout = 5000`, and verify FTS5 availability at startup.
4. **BM25 sign & weighting:**
   - SQLite `bm25(docs_fts, 10.0, 4.0, 1.0)` returns **negative** floats (more negative = better match).
   - Always sort `ORDER BY bm25(docs_fts, 10.0, 4.0, 1.0) ASC, d.id ASC` and negate `-bm25(...)` for display scores.
5. **Empty snippet fallback:**
   - `snippet(docs_fts, 2, ...)` returns empty when a query matches only `title` or `rel_path`. Always fall back to `substr(docs_fts.body, 1, 160)`.
6. **Safe FTS5 query handling:**
   - Default search mode must sanitize input: handle unbalanced quotes literally, escape `"` as `""`, neutralize bare operators (`AND`/`OR`/`NOT`/`NEAR`), and wrap searchable tokens in quotes.
   - If sanitization yields zero tokens (e.g., `""`, `---`, `???`), return `[]` immediately—never execute `MATCH ''` (raises `OperationalError`).
   - Only `--raw` passes queries directly to `MATCH`, catching `sqlite3.OperationalError` and exiting with code `2`.
7. **Root-scoped pruning & resolution:**
   - `nex index <root>` must **only** prune missing `rel_path` entries and resolve `links` belonging to that `root_id`. Never touch other roots.
8. **Two-tier incremental sync:**
   - Skip file I/O when `(size_bytes, mtime_ns)` match (unless `--force`).
   - If stat changed but `sha256` matches, update metadata (`size_bytes`, `mtime_ns`, `indexed_at`) **without** rewriting `docs_fts` or `links`.
9. **Link parsing & edge lifecycle:**
   - Extract links **only** from `.md` / `.markdown` files after stripping fenced code blocks and inline code spans.
   - Skip image embeds (`![...](...)`), external schemes (`http://`, `https://`, `mailto:`, `tel:`), and `#anchor`-only links.
   - Preserve `ON DELETE SET NULL` on `links.target_doc_id` so deleted targets become dangling (`NULL`), and re-run root-scoped resolution whenever `added + updated + deleted > 0`.

---

## 4. Environment, Testing & Verification (`uv` + `pytest`)

This project uses **`uv`** for environment/package management and **`pytest`** for testing.

```bash
# Sync dev environment
uv sync

# Run full test suite
uv run pytest

# Run CLI during development
uv run nex status
```

### Required Edge-Case Coverage
Before considering any slice complete, verify with `pytest` (using `tmp_path` and `monkeypatch` fixtures):
- **Incremental sync:** Cold index, warm 0-change no-op (`added=0, updated=0, deleted=0`), `touch` without edit (no FTS5 rewrite), single-file edit, single-file delete, multi-root isolation.
- **Query safety & ranking:** Special chars (`c++`, `foo-bar`, `"unclosed`, `NOT`, `---`, `file.py`), title > path > body ranking, `--raw` invalid syntax returning exit code `2`, `--json` schema stability.
- **Corpus edge cases:** `0`-byte files, binary files (`\x00` in first 8 KiB), malformed UTF-8 bytes, symlink loops (`follow_symlinks=False`), oversized files (`> 2 MiB`).
- **Links:** Links inside code fences/inline code ignored, external URLs ignored, forward references resolved on subsequent runs, deleted targets reverting inbound links to `NULL`.
- **Performance targets (1,000-doc fixture, ~2–5 MB text):** Cold index `< 2.0s`, warm no-op `< 150ms`, search `< 25ms`.

---

## 5. Conventions for Code & Changes

- Use `pathlib.Path` and POSIX-normalized `rel_path` (`as_posix()`) in DB storage.
- Store timestamps as integer UTC epoch milliseconds (`time.time_ns() // 1_000_000`).
- Keep CLI `--json` output deterministic and free of ANSI escape codes. Only emit ANSI styling when `sys.stdout.isatty()` and `--json` is not set.
- Do not change SQLite schema without updating `PRAGMA user_version` and documenting the change in `spec.md`.