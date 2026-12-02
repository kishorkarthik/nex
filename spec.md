# `nex` (v0) Specification

## 1. Overview
`nex` is a local-first search and context retrieval CLI for personal notes, technical documentation, essays, and project files. It uses Python's standard library and SQLite FTS5 (`porter unicode61` + BM25) to deliver fast, deterministic, ranked lexical search and document reference tracking with zero external runtime dependencies.

### Design Principles
- **First-principles abstraction:** Minimal primitives (`roots`, `documents`, `docs_fts`, `links`) without wrapper bloat.
- **Simple primitives, high leverage:** Pure parsing/query functions paired with a thin SQLite/CLI shell.
- **Empiricism over hype:** Measure latency, throughput, ranking behavior, and edge cases against real corpora.
- **Pragmatic shippability:** Deliver working vertical slices early and tune from measured bottlenecks.

### Explicit Non-Goals (v0)
- Vector embeddings, semantic/neural reranking, or external search servers.
- Cloud sync, multi-user auth, or web/GUI frontends.
- Background file watchers/daemons or PageRank/graph authority tuning.

---

## 2. Corpus, Ignored Files & Extraction Rules

### Database Location
- Default path: `$XDG_DATA_HOME/nex/nex.db` (fallback `~/.local/share/nex/nex.db`).
- Overrides: `--db <path>` CLI flag or `NEX_DB` environment variable (`--db` takes precedence).

### Supported File Extensions (Default)
- **Prose / Docs:** `.md`, `.markdown`, `.txt`, `.rst`
- **Code / Config:** `.py`, `.sh`, `.sql`, `.toml`, `.yaml`, `.yml`, `.json`
- Overridable at index time via `--ext` (comma-separated, e.g. `--ext .md,.txt`).

### Traversal & Safety Rules
- **Symlinks:** `follow_symlinks=False` (prevents symlink cycles).
- **Ignored directories:** `.git`, `.hg`, `.svn`, `node_modules`, `.venv`, `venv`, `__pycache__`, `.mypy_cache`, `.pytest_cache`, `dist`, `build`, `target`, `.nex`.
- **Max file size:** `2 MiB` (`2_097_152` bytes) by default; overridable via `--max-size`. Larger files are skipped and counted in stats.
- **Binary detection:** Inspect the first `8192` bytes; if `\x00` is present, skip as binary.
- **Decoding:** UTF-8 with `errors="replace"` fallback so malformed byte sequences do not abort an index run.
- **Empty files:** `0`-byte files are indexed as valid documents with an empty `body` so they remain discoverable by title and path.

### Title Extraction
- **Markdown (`.md`, `.markdown`):** First ATX H1 (`^#\s+(.+)$`) outside fenced code blocks (` ``` ` / `~~~`); fallback to filename stem (`path.stem`).
- **All other formats:** Filename (`path.name`).

---

## 3. SQLite Architecture & Schema

### Connection Pragmas
Every SQLite connection executes:
```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;
```
Startup verifies FTS5 availability in the Python `sqlite3` runtime and tracks schema version with `PRAGMA user_version = 1;`.

### Tables, Virtual Table & Trigger

```sql
-- 1. Indexed root directories (isolates pruning and link resolution)
CREATE TABLE IF NOT EXISTS roots (
    id              INTEGER PRIMARY KEY,
    path            TEXT NOT NULL UNIQUE,      -- canonical absolute path
    last_indexed_at INTEGER                    -- UTC epoch ms
);

-- 2. Document metadata & incremental sync state (no duplicate body column)
CREATE TABLE IF NOT EXISTS documents (
    id              INTEGER PRIMARY KEY,
    root_id         INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
    rel_path        TEXT NOT NULL,             -- POSIX relative path within root
    abs_path        TEXT NOT NULL,             -- canonical absolute path
    title           TEXT NOT NULL,
    ext             TEXT NOT NULL,             -- lowercase with leading dot
    size_bytes      INTEGER NOT NULL,
    mtime_ns        INTEGER NOT NULL,
    sha256          TEXT NOT NULL,
    indexed_at      INTEGER NOT NULL,          -- UTC epoch ms
    UNIQUE (root_id, rel_path)
);

CREATE INDEX IF NOT EXISTS idx_documents_ext ON documents(ext);
CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);

-- 3. Content-bearing FTS5 table (rowid == documents.id; body stored once)
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    title,
    rel_path,
    body,
    tokenize = 'porter unicode61'
);

-- Keep docs_fts synchronized on single-doc delete or root cascade delete
CREATE TRIGGER IF NOT EXISTS trg_documents_ad
AFTER DELETE ON documents
BEGIN
    DELETE FROM docs_fts WHERE rowid = OLD.id;
END;

-- 4. Document reference graph
CREATE TABLE IF NOT EXISTS links (
    id              INTEGER PRIMARY KEY,
    source_doc_id   INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    target_raw      TEXT NOT NULL,             -- target as written (alias stripped)
    target_norm     TEXT NOT NULL,             -- normalized path/stem (fragment stripped)
    target_doc_id   INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    link_type       TEXT NOT NULL CHECK (link_type IN ('markdown', 'wikilink')),
    line_no         INTEGER
);

CREATE INDEX IF NOT EXISTS idx_links_source ON links(source_doc_id);
CREATE INDEX IF NOT EXISTS idx_links_target ON links(target_doc_id);
CREATE INDEX IF NOT EXISTS idx_links_target_norm ON links(target_norm);
```

---

## 4. Incremental Indexing & Link Resolution

### Two-Tier Incremental Sync
For each file under a canonical `root`:
1. **Stat fast path:** If `(root_id, rel_path)` exists in `documents` and both `size_bytes` and `mtime_ns` match (and `--force` is not set), skip all file I/O.
2. **Content-hash check:** Read bytes, reject binary (`\x00`), compute `sha256`.
   - If `sha256` matches stored hash (e.g., `touch` without edit): update `size_bytes`, `mtime_ns`, and `indexed_at` only; do not rewrite `docs_fts` or `links`.
   - If new or `sha256` changed: decode text, extract `title` and `links`, upsert `documents` and `docs_fts` (`rowid = documents.id`), and replace outbound rows in `links`.
3. **Scoped pruning:** Delete rows in `documents` for `root_id` whose `rel_path` was not visited in the current scan. `trg_documents_ad` removes FTS5 entries, `ON DELETE CASCADE` removes outbound links, and `ON DELETE SET NULL` reverts inbound links to dangling (`target_doc_id = NULL`).

### Link Extraction & Resolution Rules
- **Extraction scope:** `.md` and `.markdown` files only (prevents false positives in code/JSON).
- **Code exclusion:** Strip fenced code blocks (` ``` ` / `~~~`) and inline code spans (`` `...` ``) before matching.
- **Syntaxes:**
  - Markdown links: `[label](target)` — skip image embeds `![alt](...)`, external schemes (`http://`, `https://`, `mailto:`, `tel:`), and same-page anchors (`#section`).
  - Wikilinks: `[[target]]`, `[[target#heading]]`, `[[target|alias]]`.
- **Normalization & Resolution:**
  - Strip `|alias` for `target_raw`; strip `#fragment`, URL-unescape, and normalize POSIX separators for `target_norm`.
  - Whenever `added + updated + deleted > 0` for a `root_id`, run a root-scoped resolution pass:
    - Relative/path targets resolve from the source file's directory against `documents.rel_path` (exact match, then `+ .md`).
    - Bare wikilink targets match exact `rel_path` without extension first, then unique filename stem within `root_id`.
    - Missing or ambiguous targets remain `target_doc_id = NULL` (forward references resolve automatically in later index runs once the target file appears).

---

## 5. Query Semantics & Ranking

### Safe vs. Raw Query Mode
- **Safe mode (default):**
  - Tokenize query respecting balanced double-quoted phrases; treat an unmatched quote literally rather than raising an error.
  - Escape internal `"` as `""`, wrap each token containing searchable characters in `"..."`, and join with spaces (implicit `AND`).
  - Queries that reduce to empty/punctuation-only (e.g. `""`, `---`, `???`) return `0` matches immediately without hitting `MATCH`.
- **Raw mode (`--raw`):**
  - Pass query string directly to `docs_fts MATCH ?` for FTS5 operators (`OR`, `NOT`, `NEAR`, prefix `*`, column filters).
  - Catch `sqlite3.OperationalError`, print a concise diagnostic to `stderr`, and exit with code `2`.

### Ranking & Excerpts
- **Weights:** `bm25(docs_fts, 10.0, 4.0, 1.0)` over `(title, rel_path, body)`.
- **Ordering:** `ORDER BY bm25(docs_fts, 10.0, 4.0, 1.0) ASC, d.id ASC` (FTS5 returns negative BM25 values; lower is more relevant).
- **Display score:** `-bm25(...)` (positive float, higher is better).
- **Snippet:** `snippet(docs_fts, 2, '<mark>', '</mark>', '...', 24)`. If empty (match occurred only in `title` or `rel_path`), fall back to `substr(docs_fts.body, 1, 160)`. Render `<mark>` as ANSI bold when stdout is a TTY, strip in plain non-TTY output, or emit cleanly in `--json`.

---

## 6. CLI Contract

```text
nex index  <path>... [--db PATH] [--ext EXT,...] [--max-size MB] [--force] [-v]
nex search <query>   [--db PATH] [-n/--limit N] [--root PATH] [--path PREFIX] [--ext EXT] [--raw] [--json]
nex status           [--db PATH] [--json]
```

### Subcommands
- `nex index`: Indexes one or more directory roots sequentially in per-root transactions and prints summary counts (`added`, `updated`, `unchanged`, `deleted`, `skipped_binary`, `skipped_too_large`, `elapsed_ms`).
- `nex search`: Returns ranked matches (`score`, `title`, `abs_path`, `rel_path`, `ext`, `snippet`). Default `--limit 10`.
- `nex status`: Reports DB path, DB size on disk, registered roots (with doc counts and `last_indexed_at`), total documents, total links, resolved links, and dangling links.

### Exit Codes
- `0`: Success (including a valid search returning 0 matches).
- `1`: Runtime or I/O error (missing root path, unreadable DB, missing FTS5 support).
- `2`: Invalid CLI arguments or `--raw` FTS5 syntax error.

---

## 7. Module Layout

```text
nex/
├── pyproject.toml        # zero third-party runtime deps; console script `nex = nex.cli:main`
├── src/nex/
│   ├── __init__.py
│   ├── db.py             # DB path resolution, pragmas, FTS5 check, schema init
│   ├── parse.py          # pure functions: decode, title, links, safe query sanitization
│   ├── index.py          # scandir walk, stat/SHA-256 diff, SQLite sync, link resolution
│   ├── search.py         # BM25 ranked search, filters, snippet fallback
│   └── cli.py            # argparse entrypoint, TTY/JSON formatting, exit codes
└── tests/
    ├── fixtures/
    ├── test_parse.py
    ├── test_index.py
    ├── test_search.py
    └── test_cli.py
```

---

## 8. Delivery Slices & Acceptance Criteria

### Delivery Plan
1. **Slice 1 — End-to-End Lexical Search:** `pyproject.toml`, `db.py`, `parse.py` (decode + title + safe query), `index.py` (scan + incremental hash + FTS5), `search.py`, `cli.py` (`index`, `search`, `status`), and unit/integration tests.
2. **Slice 2 — Link Graph & Hardening:** Markdown/wikilink extraction, root-scoped link resolution + forward-reference tests, binary/UTF-8/symlink/empty-file edge cases.
3. **Slice 3 — Benchmark & Empirical Tuning:** Synthetic 1,000-doc benchmark + real local workspace run; measure latency, throughput, and ranking quality, and adjust only where data justifies it.

### v0 Acceptance Criteria
- **Incremental sync:** Warm re-run skips 100% of unchanged files with zero file hashing (`added=0, updated=0, deleted=0`); `touch` without edits avoids FTS5/link rewrites; deleting/modifying in one root never affects another root.
- **Query safety & ranking:** Special-character queries (`c++`, `foo-bar`, `"unclosed`, `NOT`, `---`, `file.py`) succeed in safe mode; title hits outrank path hits, which outrank body-only hits; 0-byte files index cleanly.
- **Link tracking:** Links in fenced/inline code are ignored; external URLs are skipped; local links resolve accurately; forward links resolve on subsequent runs; deleted targets revert inbound links to `target_doc_id = NULL`.
- **Resilience & latency:** Binary files, invalid UTF-8, symlink loops, and oversized files never crash indexing. On 1,000 typical docs (~2–5 MB text), cold index `< 2.0s`, warm no-op `< 150ms`, and search `< 25ms`.