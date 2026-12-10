import sqlite3
from pathlib import Path

from .parse import safe_query


def search(
    connection: sqlite3.Connection,
    query: str,
    *,
    limit: int = 10,
    root: str | None = None,
    path: str | None = None,
    ext: str | None = None,
    raw: bool = False,
) -> list[dict[str, str | float]]:
    match_query = query if raw else safe_query(query)
    if not match_query:
        return []
    conditions = ["docs_fts MATCH ?"]
    params: list[object] = [match_query]
    if root is not None:
        conditions.append("r.path = ?")
        params.append(str(Path(root).expanduser().resolve()))
    if path is not None:
        prefix = path.replace("\\", "/").lstrip("/")
        conditions.append("(d.rel_path = ? OR d.rel_path LIKE ? ESCAPE '\\')")
        params.extend((prefix, _like_prefix(prefix)))
    if ext is not None:
        extension = ext.lower()
        if not extension.startswith("."):
            extension = "." + extension
        conditions.append("d.ext = ?")
        params.append(extension)
    params.append(limit)
    rows = connection.execute(
        f"""
        SELECT d.title, d.abs_path, d.rel_path, d.ext,
               -bm25(docs_fts, 10.0, 4.0, 1.0) AS score,
               COALESCE(NULLIF(snippet(docs_fts, 2, '<mark>', '</mark>', '...', 24), ''),
                        substr(docs_fts.body, 1, 160)) AS snippet
        FROM docs_fts
        JOIN documents d ON d.id = docs_fts.rowid
        JOIN roots r ON r.id = d.root_id
        WHERE {" AND ".join(conditions)}
        ORDER BY bm25(docs_fts, 10.0, 4.0, 1.0) ASC, d.id ASC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def _like_prefix(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped.rstrip("/") + "/%"
