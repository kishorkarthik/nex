import hashlib
import os
import posixpath
import sqlite3
import time
from pathlib import Path

from .parse import decode_text, extract_links, extract_title, is_binary

DEFAULT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".rst", ".py", ".sh", ".sql",
    ".toml", ".yaml", ".yml", ".json",
}
IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".mypy_cache", ".pytest_cache", "dist", "build", "target", ".nex",
}
DEFAULT_MAX_SIZE = 2 * 1024 * 1024


def index_root(
    connection: sqlite3.Connection,
    root: str | os.PathLike[str],
    *,
    extensions: set[str] | None = None,
    max_size: int = DEFAULT_MAX_SIZE,
    force: bool = False,
) -> dict[str, int | float]:
    root_path = Path(root).expanduser().resolve(strict=True)
    if not root_path.is_dir():
        raise NotADirectoryError(f"Not a directory: {root_path}")
    allowed = {ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in (extensions or DEFAULT_EXTENSIONS)}
    started = time.perf_counter()
    now = time.time_ns() // 1_000_000
    stats: dict[str, int | float] = {
        "added": 0, "updated": 0, "unchanged": 0, "deleted": 0,
        "skipped_binary": 0, "skipped_too_large": 0, "elapsed_ms": 0,
    }

    with connection:
        connection.execute(
            "INSERT INTO roots(path, last_indexed_at) VALUES (?, ?) "
            "ON CONFLICT(path) DO NOTHING",
            (str(root_path), now),
        )
        root_id = connection.execute(
            "SELECT id FROM roots WHERE path = ?", (str(root_path),)
        ).fetchone()["id"]
        existing = {
            row["rel_path"]: row
            for row in connection.execute(
                "SELECT * FROM documents WHERE root_id = ?", (root_id,)
            )
        }
        visited: set[str] = set()

        for path, rel_path, file_stat in _walk(root_path, allowed):
            visited.add(rel_path)
            previous = existing.get(rel_path)
            if file_stat.st_size > max_size:
                stats["skipped_too_large"] += 1
                continue
            if previous and not force and (
                previous["size_bytes"] == file_stat.st_size
                and previous["mtime_ns"] == file_stat.st_mtime_ns
            ):
                stats["unchanged"] += 1
                continue

            data = path.read_bytes()
            if is_binary(data):
                stats["skipped_binary"] += 1
                continue
            digest = hashlib.sha256(data).hexdigest()
            if previous and not force and previous["sha256"] == digest:
                connection.execute(
                    "UPDATE documents SET size_bytes = ?, mtime_ns = ?, indexed_at = ? WHERE id = ?",
                    (file_stat.st_size, file_stat.st_mtime_ns, now, previous["id"]),
                )
                stats["unchanged"] += 1
                continue

            extension = path.suffix.lower()
            text = decode_text(data)
            title = extract_title(text, path.name, extension)
            if previous:
                doc_id = previous["id"]
                connection.execute(
                    """
                    UPDATE documents
                    SET abs_path = ?, title = ?, ext = ?, size_bytes = ?, mtime_ns = ?,
                        sha256 = ?, indexed_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(path.resolve()), title, extension, file_stat.st_size,
                        file_stat.st_mtime_ns, digest, now, doc_id,
                    ),
                )
                connection.execute("DELETE FROM docs_fts WHERE rowid = ?", (doc_id,))
                connection.execute("DELETE FROM links WHERE source_doc_id = ?", (doc_id,))
                stats["updated"] += 1
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO documents(
                        root_id, rel_path, abs_path, title, ext, size_bytes,
                        mtime_ns, sha256, indexed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        root_id, rel_path, str(path.resolve()), title, extension,
                        file_stat.st_size, file_stat.st_mtime_ns, digest, now,
                    ),
                )
                doc_id = cursor.lastrowid
                stats["added"] += 1

            connection.execute(
                "INSERT INTO docs_fts(rowid, title, rel_path, body) VALUES (?, ?, ?, ?)",
                (doc_id, title, rel_path, text),
            )
            links = extract_links(text, extension)
            connection.executemany(
                """
                INSERT INTO links(source_doc_id, target_raw, target_norm, link_type, line_no)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (doc_id, link["target_raw"], link["target_norm"], link["link_type"], link["line_no"])
                    for link in links
                ],
            )

        stale = [
            row["id"]
            for rel_path, row in existing.items()
            if rel_path not in visited
        ]
        if stale:
            connection.executemany("DELETE FROM documents WHERE id = ?", [(doc_id,) for doc_id in stale])
            stats["deleted"] += len(stale)
        if stats["added"] + stats["updated"] + stats["deleted"]:
            _resolve_links(connection, root_id)
        connection.execute("UPDATE roots SET last_indexed_at = ? WHERE id = ?", (now, root_id))

    stats["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return stats


def _walk(root: Path, extensions: set[str]):
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in IGNORED_DIRS:
                        pending.append(Path(entry.path))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                path = Path(entry.path)
                if path.suffix.lower() not in extensions:
                    continue
                file_stat = entry.stat(follow_symlinks=False)
                yield path, path.relative_to(root).as_posix(), file_stat


def _resolve_links(connection: sqlite3.Connection, root_id: int) -> None:
    documents = connection.execute(
        "SELECT id, rel_path FROM documents WHERE root_id = ?", (root_id,)
    ).fetchall()
    by_path = {row["rel_path"]: row["id"] for row in documents}
    by_stem: dict[str, list[int]] = {}
    by_extensionless: dict[str, list[int]] = {}
    for row in documents:
        relative = row["rel_path"]
        stem = relative.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        by_stem.setdefault(stem, []).append(row["id"])
        if "." in relative.rsplit("/", 1)[-1]:
            extensionless = relative.rsplit(".", 1)[0]
            by_extensionless.setdefault(extensionless, []).append(row["id"])

    for link in connection.execute(
        """
        SELECT l.id, l.target_norm, l.link_type, d.rel_path AS source_path
        FROM links l JOIN documents d ON d.id = l.source_doc_id
        WHERE d.root_id = ?
        """,
        (root_id,),
    ).fetchall():
        normalized = link["target_norm"]
        if not normalized:
            continue
        candidate = posixpath.normpath(posixpath.join(posixpath.dirname(link["source_path"]), normalized))
        target_id = by_path.get(candidate)
        if target_id is None:
            target_id = by_path.get(candidate + ".md")
        if target_id is None and link["link_type"] == "wikilink" and "/" not in normalized:
            exact = by_extensionless.get(normalized, [])
            if len(exact) == 1:
                target_id = exact[0]
            if target_id is None:
                candidates = by_stem.get(normalized.rsplit("/", 1)[-1], [])
                if len(candidates) == 1:
                    target_id = candidates[0]
        connection.execute("UPDATE links SET target_doc_id = ? WHERE id = ?", (target_id, link["id"]))
