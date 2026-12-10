import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS roots (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    last_indexed_at INTEGER
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    root_id INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    abs_path TEXT NOT NULL,
    title TEXT NOT NULL,
    ext TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    indexed_at INTEGER NOT NULL,
    UNIQUE (root_id, rel_path)
);

CREATE INDEX IF NOT EXISTS idx_documents_ext ON documents(ext);
CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);

CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    title,
    rel_path,
    body,
    tokenize = 'porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_documents_ad
AFTER DELETE ON documents
BEGIN
    DELETE FROM docs_fts WHERE rowid = OLD.id;
END;

CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY,
    source_doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    target_raw TEXT NOT NULL,
    target_norm TEXT NOT NULL,
    target_doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    link_type TEXT NOT NULL CHECK (link_type IN ('markdown', 'wikilink')),
    line_no INTEGER
);

CREATE INDEX IF NOT EXISTS idx_links_source ON links(source_doc_id);
CREATE INDEX IF NOT EXISTS idx_links_target ON links(target_doc_id);
CREATE INDEX IF NOT EXISTS idx_links_target_norm ON links(target_norm);
"""


def resolve_db_path(db_path: str | os.PathLike[str] | None = None) -> Path:
    if db_path is not None:
        return Path(db_path).expanduser()
    if os.environ.get("NEX_DB"):
        return Path(os.environ["NEX_DB"]).expanduser()
    if os.environ.get("XDG_DATA_HOME"):
        return Path(os.environ["XDG_DATA_HOME"]).expanduser() / "nex" / "nex.db"
    return Path.home() / ".local" / "share" / "nex" / "nex.db"


def connect_db(db_path: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
    path = resolve_db_path(db_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    connection.execute("PRAGMA busy_timeout = 5000")
    try:
        connection.execute("CREATE VIRTUAL TABLE temp.nex_fts5_check USING fts5(value)")
        connection.execute("DROP TABLE temp.nex_fts5_check")
    except sqlite3.OperationalError as exc:
        connection.close()
        raise RuntimeError("SQLite FTS5 support is required") from exc
    init_db(connection)
    return connection


def init_db(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, SCHEMA_VERSION):
        raise RuntimeError(f"Unsupported database schema version: {version}")
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def get_status(connection: sqlite3.Connection, db_path: Path) -> dict:
    roots = [
        {
            "path": row["path"],
            "documents": row["documents"],
            "last_indexed_at": row["last_indexed_at"],
        }
        for row in connection.execute(
            """
            SELECT r.path, r.last_indexed_at, COUNT(d.id) AS documents
            FROM roots r LEFT JOIN documents d ON d.root_id = r.id
            GROUP BY r.id ORDER BY r.path
            """
        )
    ]
    totals = connection.execute(
        """
        SELECT (SELECT COUNT(*) FROM documents) AS documents,
               (SELECT COUNT(*) FROM links) AS links,
               (SELECT COUNT(*) FROM links WHERE target_doc_id IS NOT NULL) AS resolved_links
        """
    ).fetchone()
    return {
        "db_path": str(db_path),
        "db_size_bytes": db_path.stat().st_size if db_path.exists() else 0,
        "roots": roots,
        "documents": totals["documents"],
        "links": totals["links"],
        "resolved_links": totals["resolved_links"],
        "dangling_links": totals["links"] - totals["resolved_links"],
    }
