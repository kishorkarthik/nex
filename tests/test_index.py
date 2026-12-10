import os

from nex.db import connect_db
from nex.index import index_root


def _db(path):
    return connect_db(path)


def test_incremental_sync_and_fts_delete_trigger(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    note = root / "note.md"
    note.write_text("# First\ncontent", encoding="utf-8")
    connection = _db(tmp_path / "nex.db")
    try:
        cold = index_root(connection, root)
        assert cold["added"] == 1
        warm = index_root(connection, root)
        assert (warm["added"], warm["updated"], warm["deleted"], warm["unchanged"]) == (0, 0, 0, 1)

        old_mtime = note.stat().st_mtime_ns
        os.utime(note, ns=(old_mtime + 1_000_000, old_mtime + 1_000_000))
        touched = index_root(connection, root)
        assert touched["unchanged"] == 1

        note.write_text("# Second\nchanged", encoding="utf-8")
        updated = index_root(connection, root)
        assert updated["updated"] == 1
        assert connection.execute("SELECT title FROM docs_fts").fetchone()[0] == "Second"

        note.unlink()
        deleted = index_root(connection, root)
        assert deleted["deleted"] == 1
        assert connection.execute("SELECT COUNT(*) FROM docs_fts").fetchone()[0] == 0
    finally:
        connection.close()


def test_pruning_and_link_resolution_are_root_scoped(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "source.md").write_text("[target](target.md)", encoding="utf-8")
    (first / "target.md").write_text("# Target", encoding="utf-8")
    (second / "keep.md").write_text("# Keep", encoding="utf-8")
    connection = _db(tmp_path / "nex.db")
    try:
        index_root(connection, first)
        index_root(connection, second)
        link = connection.execute("SELECT target_doc_id FROM links").fetchone()
        assert link["target_doc_id"] is not None
        (first / "target.md").unlink()
        result = index_root(connection, first)
        assert result["deleted"] == 1
        assert connection.execute("SELECT target_doc_id FROM links").fetchone()[0] is None
        assert connection.execute(
            "SELECT COUNT(*) FROM documents d JOIN roots r ON r.id=d.root_id WHERE r.path=?",
            (str(second.resolve()),),
        ).fetchone()[0] == 1
    finally:
        connection.close()


def test_changed_stat_with_same_hash_does_not_rewrite_fts_or_links(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    file = root / "note.md"
    file.write_text("[target](target.md)", encoding="utf-8")
    (root / "target.md").write_text("target", encoding="utf-8")
    connection = _db(tmp_path / "nex.db")
    try:
        index_root(connection, root)
        doc_id = connection.execute(
            "SELECT id FROM documents WHERE rel_path='note.md'"
        ).fetchone()[0]
        original_time = file.stat().st_mtime_ns
        os.utime(file, ns=(original_time + 2_000_000, original_time + 2_000_000))
        before = connection.execute(
            "SELECT indexed_at FROM documents WHERE id=?", (doc_id,)
        ).fetchone()[0]
        statements = []
        connection.set_trace_callback(statements.append)
        result = index_root(connection, root)
        connection.set_trace_callback(None)
        after = connection.execute(
            "SELECT indexed_at FROM documents WHERE id=?", (doc_id,)
        ).fetchone()[0]
        assert result["unchanged"] == 2
        assert not any("docs_fts" in statement or "links" in statement for statement in statements)
        assert connection.execute("SELECT COUNT(*) FROM links").fetchone()[0] == 1
        assert after >= before
    finally:
        connection.close()


def test_empty_binary_malformed_oversized_and_symlink_files(tmp_path):
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "empty.md").write_bytes(b"")
    (root / "malformed.txt").write_bytes(b"\xff")
    (root / "binary.md").write_bytes(b"\x00")
    (root / "large.md").write_bytes(b"larger than limit")
    (root / "linked.md").symlink_to(root / "empty.md")
    (root / "cycle").symlink_to(root, target_is_directory=True)
    connection = _db(tmp_path / "nex.db")
    try:
        result = index_root(connection, root, max_size=5)
        assert result["added"] == 2
        assert result["skipped_binary"] == 1
        assert result["skipped_too_large"] == 1
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 2
        assert connection.execute(
            "SELECT body FROM docs_fts WHERE rel_path='empty.md'"
        ).fetchone()[0] == ""
        assert "\ufffd" in connection.execute(
            "SELECT body FROM docs_fts WHERE rel_path='malformed.txt'"
        ).fetchone()[0]
    finally:
        connection.close()
