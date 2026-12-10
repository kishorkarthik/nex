# nex

**Fast, local-first ranked search and link indexing for notes, docs, and project files—built on Python stdlib + SQLite FTS5.**

`nex` indexes local directories incrementally into a single SQLite database, ranks multi-term queries with BM25, tracks Markdown/wikilink references between documents, and outputs deterministic terminal or `--json` results with zero external runtime dependencies.

---

## Why `nex`?

- **vs. `grep` / `ripgrep` (`rg`):** `rg` searches lines without ranking. For topic/concept lookups across hundreds or thousands of notes, specs, and docs—where terms span different paragraphs and phrasing varies—`nex` returns the top-$k$ most relevant documents in one shot (`title > path > body`, Porter stemming, length normalization).
- **vs. heavy RAG / vector stacks:** No embedding models, no background daemons, no external servers, and no GPU/API overhead. Just deterministic lexical retrieval in a portable SQLite file.
- **Built for both terminals and AI agents:** Safe query parsing (no crashes on `c++`, `foo-bar`, or stray quotes), bounded snippets, root-scoped filtering, and clean `--json` output cut multi-turn search loops down to a single call.

### When to Use `nex` vs. `ripgrep`

| Task                                               | Use       | Why                                                                       |
| :------------------------------------------------- | :-------- | :------------------------------------------------------------------------ |
| Search notes, specs, ADRs, or docs by topic        | **`nex`** | BM25 ranking, stemming, cross-paragraph recall, compact snippets          |
| Trace exact code symbols, regexes, or line numbers | **`rg`**  | Exact punctuation/symbol matching (`->`, `::`, `_`), regexes, `file:line` |
| Verify edits seconds after changing source code    | **`rg`**  | Zero index staleness on live disk (`nex` relies on `nex index`)           |

---

## Features (v0)

- **Zero runtime dependencies:** Python standard library + built-in `sqlite3` (FTS5).
- **Incremental indexing:** Two-tier `(size_bytes, mtime_ns)` fast path + `SHA-256` content hashing skips unchanged files with zero redundant writes and prunes deleted files per root.
- **BM25 ranked search:** Content-bearing FTS5 (`porter unicode61`) weighted across `title` (`10.0`), `rel_path` (`4.0`), and `body` (`1.0`).
- **Safe-by-default queries:** Automatically sanitizes punctuation, stray quotes, and bare FTS5 operators; opt into full FTS5 syntax anytime with `--raw`.
- **Link graph tracking:** Extracts Markdown links (`[label](target)`) and wikilinks (`[[target]]`, `[[target#heading]]`, `[[target|alias]]`) outside code blocks and resolves local targets (including forward references) inside SQLite.
- **Scriptable CLI:** Structured `--json` output and predictable exit codes (`0` ok, `1` I/O/runtime error, `2` usage or `--raw` syntax error).

---

## Installation

Requires **Python 3.14+** with SQLite FTS5 enabled (included in standard Python builds on Linux, macOS, and Windows).

```bash
git clone <repo-url>
cd nex
pip install -e .
```

Or install as an isolated CLI tool with `pipx` / `uv`:

```bash
uv tool install .
# or: pipx install .
```

---

## Quick Start

### 1. Index one or more directories

```bash
nex index ~/notes ~/projects/my-app/docs
```

Re-running `nex index` skips unchanged files via `(size, mtime_ns)` and only re-parses modified or newly added files, while pruning deleted files scoped to that root.

### 2. Search

```bash
# Ranked terminal output
nex search "sqlite lock concurrency"

# Top 5 results as JSON (ideal for scripts & AI agents)
nex search "architecture" -n 5 --json

# Filter by extension, path prefix, or root
nex search "migration" --ext .md --path docs/ --root ~/projects/my-app/docs

# Use raw SQLite FTS5 syntax (OR, NOT, NEAR, prefix*)
nex search 'sqlite AND (wal OR "write ahead") NOT legacy' --raw
```

### 3. Check index status

```bash
nex status
nex status --json
```

---

## CLI Reference

```text
nex index  <path>... [--db PATH] [--ext EXT,...] [--max-size MB] [--force] [-v]
nex search <query>   [--db PATH] [-n/--limit N] [--root PATH] [--path PREFIX] [--ext EXT] [--raw] [--json]
nex status           [--db PATH] [--json]
```

### Example `--json` Output (`nex search`)

```json
[
  {
    "title": "SQLite Concurrency Notes",
    "abs_path": "/home/user/notes/db/sqlite-wal.md",
    "rel_path": "db/sqlite-wal.md",
    "ext": ".md",
    "score": 8.4215,
    "snippet": "...enabling <mark>WAL</mark> mode avoids reader/writer <mark>lock</mark> contention..."
  }
]
```

### Exit Codes

- `0`: Success (including a valid search that returns `0` matches).
- `1`: Runtime or I/O error (missing root directory, unreadable DB, missing FTS5 support).
- `2`: Invalid CLI arguments or FTS5 syntax error in `--raw` mode.

---

## Defaults & Indexing Behavior

- **Database path:** `$XDG_DATA_HOME/nex/nex.db` (defaults to `~/.local/share/nex/nex.db`). Override with `--db <path>` or `NEX_DB`.
- **Default extensions:** `.md`, `.markdown`, `.txt`, `.rst`, `.py`, `.sh`, `.sql`, `.toml`, `.yaml`, `.yml`, `.json` (override with `--ext`).
- **Ignored directories:** `.git`, `.hg`, `.svn`, `node_modules`, `.venv`, `venv`, `__pycache__`, `.mypy_cache`, `.pytest_cache`, `dist`, `build`, `target`, `.nex`.
- **Safety limits:** Does not follow symlinks (`follow_symlinks=False`), skips binary files (`\x00` check in first 8 KiB), skips files `> 2 MiB` (override with `--max-size`), decodes UTF-8 with `errors="replace"`, and indexes `0`-byte files by title/path.
- **Link parsing:** Runs on `.md` and `.markdown` files only (ignoring fenced code blocks and inline code spans). Unresolved or ambiguous targets are stored with `target_doc_id = NULL` and resolved automatically on later runs if the target appears.

---

## Architecture

`nex` keeps a minimal 5-module layout over four SQLite primitives (`roots`, `documents`, `docs_fts`, `links`):

```text
src/nex/
├── db.py       # DB path resolution, WAL/FK pragmas, FTS5 check, schema init
├── parse.py    # Pure functions: decode, title/link extraction, safe query sanitizer
├── index.py    # scandir walk, stat/SHA-256 diff, SQLite sync, link resolution
├── search.py   # BM25 ranked search, filters, snippet fallback
└── cli.py      # argparse entrypoint, TTY/JSON formatting, exit codes
```

Body text is stored once inside the content-bearing `docs_fts` virtual table (`docs_fts.rowid == documents.id`), kept in sync automatically via an `AFTER DELETE` trigger on `documents`.

---

## Performance Targets & Non-Goals (v0)

- **Target benchmarks (1,000 typical docs, ~2–5 MB text):**
  - Cold index: `< 2.0s`
  - Warm no-op re-index: `< 150ms`
  - Search query: `< 25ms`
- **Explicit non-goals in v0:** Vector/semantic embeddings, background file watchers/daemons, cloud sync, web/GUI frontends, and PageRank tuning.

---

## Development & Tests

```bash
uv run pytest
```

See [`spec.md`](./spec.md) for the full technical specification, schema details, and v0 acceptance criteria. The `nex` command is provided by `nex.cli:main`.
