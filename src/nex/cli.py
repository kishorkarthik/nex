import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing

from .db import connect_db, get_status, resolve_db_path
from .index import DEFAULT_EXTENSIONS, DEFAULT_MAX_SIZE, index_root
from .search import search

_MARK = re.compile(r"</?mark>")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nex", description="Local ranked document search")
    commands = parser.add_subparsers(dest="command", required=True)

    index_parser = commands.add_parser("index", help="Index one or more directory roots")
    index_parser.add_argument("paths", nargs="+")
    index_parser.add_argument("--db")
    index_parser.add_argument("--ext", help="Comma-separated extensions to index")
    index_parser.add_argument("--max-size", type=float, default=2.0, metavar="MB")
    index_parser.add_argument("--force", action="store_true")
    index_parser.add_argument("-v", "--verbose", action="store_true")

    search_parser = commands.add_parser("search", help="Search indexed documents")
    search_parser.add_argument("query")
    search_parser.add_argument("--db")
    search_parser.add_argument("-n", "--limit", type=int, default=10)
    search_parser.add_argument("--root")
    search_parser.add_argument("--path")
    search_parser.add_argument("--ext")
    search_parser.add_argument("--raw", action="store_true")
    search_parser.add_argument("--json", action="store_true")

    status_parser = commands.add_parser("status", help="Show index status")
    status_parser.add_argument("--db")
    status_parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parse_argv = list(sys.argv[1:] if argv is None else argv)
    punctuation_query = "nex-punctuation-only-query"
    if parse_argv and parse_argv[0] == "search":
        value_options = {"--db", "-n", "--limit", "--root", "--path", "--ext"}
        boolean_options = {"--raw", "--json"}
        needs_value = False
        for index, value in enumerate(parse_argv[1:], start=1):
            if needs_value:
                needs_value = False
                continue
            if value in value_options:
                needs_value = True
                continue
            if value in boolean_options or any(
                value.startswith(option + "=") for option in value_options
            ):
                continue
            if value == "---":
                parse_argv[index] = punctuation_query
            break
    args = parser.parse_args(parse_argv)
    if args.command == "search" and args.query == punctuation_query:
        args.query = "---"
    if args.command == "search" and args.limit < 1:
        parser.error("--limit must be greater than zero")
    if args.command == "index" and args.max_size <= 0:
        parser.error("--max-size must be greater than zero")

    db_path = resolve_db_path(args.db)
    try:
        with closing(connect_db(db_path)) as connection:
            if args.command == "index":
                extensions = (
                    {part.strip().lower() for part in args.ext.split(",") if part.strip()}
                    if args.ext is not None
                    else DEFAULT_EXTENSIONS
                )
                if not extensions:
                    parser.error("--ext must contain at least one extension")
                for root in args.paths:
                    stats = index_root(
                        connection,
                        root,
                        extensions=extensions,
                        max_size=int(args.max_size * 1024 * 1024),
                        force=args.force,
                    )
                    print(f"{root}: " + " ".join(
                        f"{key}={value}" for key, value in stats.items()
                    ))
                    if args.verbose:
                        print(f"  indexed root {root}")
                return 0
            if args.command == "search":
                results = search(
                    connection,
                    args.query,
                    limit=args.limit,
                    root=args.root,
                    path=args.path,
                    ext=args.ext,
                    raw=args.raw,
                )
                if args.json:
                    print(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    _print_results(results)
                return 0
            status = get_status(connection, db_path)
            if args.json:
                print(json.dumps(status, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                _print_status(status)
            return 0
    except sqlite3.OperationalError as exc:
        if args.command == "search" and args.raw:
            print(f"nex: invalid FTS5 query: {exc}", file=sys.stderr)
            return 2
        print(f"nex: {exc}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, sqlite3.DatabaseError, ValueError) as exc:
        print(f"nex: {exc}", file=sys.stderr)
        return 1


def _print_results(results: list[dict]) -> None:
    if not results:
        print("No results.")
        return
    tty = sys.stdout.isatty()
    for result in results:
        snippet = result["snippet"]
        if tty:
            snippet = snippet.replace("<mark>", "\x1b[1m").replace("</mark>", "\x1b[0m")
        else:
            snippet = _MARK.sub("", snippet)
        print(f"{result['title']}  ({result['score']:.4f})")
        print(f"  {result['abs_path']}")
        if snippet:
            print(f"  {snippet}")


def _print_status(status: dict) -> None:
    print(f"Database: {status['db_path']} ({status['db_size_bytes']} bytes)")
    print(f"Documents: {status['documents']}")
    print(
        f"Links: {status['links']} "
        f"({status['resolved_links']} resolved, {status['dangling_links']} dangling)"
    )
    for root in status["roots"]:
        print(f"Root: {root['path']} ({root['documents']} documents)")
