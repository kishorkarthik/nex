import json

from nex.cli import main
from nex.db import connect_db
from nex.index import index_root
from nex.search import search


def test_title_ranks_above_path_above_body(tmp_path):
    root = tmp_path / "docs"
    (root / "path-hit").mkdir(parents=True)
    (root / "title-hit.md").write_text("# matching\nunrelated", encoding="utf-8")
    (root / "path-hit" / "matching.md").write_text("# unrelated\nnothing here", encoding="utf-8")
    (root / "body.md").write_text("# unrelated\nmatching in body", encoding="utf-8")
    connection = connect_db(tmp_path / "db.sqlite")
    try:
        index_root(connection, root)
        results = search(connection, "matching")
        assert [result["rel_path"] for result in results] == [
            "title-hit.md", "path-hit/matching.md", "body.md",
        ]
    finally:
        connection.close()


def test_special_character_safe_queries_execute(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "special.md").write_text(
        "# special\nc++ foo-bar unclosed NOT file.py", encoding="utf-8"
    )
    connection = connect_db(tmp_path / "db.sqlite")
    try:
        index_root(connection, root)
        for query in ("c++", "foo-bar", '"unclosed', "NOT", "file.py"):
            assert search(connection, query)
        assert search(connection, "---") == []
    finally:
        connection.close()


def test_raw_syntax_error_exit_code_and_json_shape(tmp_path, capsys):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "note.md").write_text("# Hello\nworld", encoding="utf-8")
    db = tmp_path / "db.sqlite"
    assert main(["index", str(root), "--db", str(db)]) == 0
    assert main(["search", '"', "--raw", "--db", str(db)]) == 2
    assert "invalid FTS5 query" in capsys.readouterr().err

    assert main(["search", "Hello", "--json", "--db", str(db)]) == 0
    results = json.loads(capsys.readouterr().out)
    assert set(results[0]) == {"title", "abs_path", "rel_path", "ext", "score", "snippet"}

    assert main(["search", "---", "--json", "--db", str(db)]) == 0
    assert json.loads(capsys.readouterr().out) == []

    assert main(["status", "--json", "--db", str(db)]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["documents"] == 1
    assert {"links", "resolved_links", "dangling_links", "roots"} <= set(status)
