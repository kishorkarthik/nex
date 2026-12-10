import posixpath
import re
import urllib.parse

_FENCE_LINE = re.compile(r"^\s*(```+|~~~+)")
_ATX_H1 = re.compile(r"^#\s+(.+?)\s*#*\s*$")
_MARKDOWN_LINK = re.compile(r"(?<!!) \[ [^\]\n]* \] \( ([^)\s]+)(?:\s+[^)]*)? \)", re.X)
_WIKILINK = re.compile(r"\[\[([^\]\n]+)\]\]")
_INLINE_CODE = re.compile(r"(`+).*?\1")
_SAFE_TOKEN = re.compile(r'"(?:[^"]|"")*"|"(?:[^"]|$)*|\S+')
_SEARCHABLE = re.compile(r"[\w]", re.UNICODE)


def decode_text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def is_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def _without_code(text: str) -> str:
    lines: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        match = _FENCE_LINE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker[0]
            elif marker[0] == fence:
                fence = None
            lines.append("")
        elif fence is None:
            lines.append(line)
        else:
            lines.append("")
    return _INLINE_CODE.sub("", "\n".join(lines))


def extract_title(text: str, filename: str, extension: str) -> str:
    if extension.lower() in {".md", ".markdown"}:
        fence: str | None = None
        for line in text.splitlines():
            marker = _FENCE_LINE.match(line)
            if marker:
                current = marker.group(1)[0]
                fence = None if fence == current else (current if fence is None else fence)
                continue
            if fence is None:
                heading = _ATX_H1.match(line)
                if heading:
                    return heading.group(1).strip()
    return filename.rsplit(".", 1)[0] if "." in filename else filename


def _normalise_target(raw: str) -> str:
    path = raw.split("#", 1)[0]
    path = urllib.parse.unquote(path).replace("\\", "/")
    if path.startswith("/"):
        path = path[1:]
    return posixpath.normpath(path) if path else ""


def extract_links(text: str, extension: str) -> list[dict[str, str | int]]:
    if extension.lower() not in {".md", ".markdown"}:
        return []
    source = _without_code(text)
    links: list[dict[str, str | int]] = []
    for line_no, line in enumerate(source.splitlines(), start=1):
        for match in _MARKDOWN_LINK.finditer(line):
            target_raw = match.group(1).strip("<>")
            if not target_raw or target_raw.startswith("#"):
                continue
            if urllib.parse.urlsplit(target_raw).scheme.lower() in {"http", "https", "mailto", "tel"}:
                continue
            links.append({
                "target_raw": target_raw,
                "target_norm": _normalise_target(target_raw),
                "link_type": "markdown",
                "line_no": line_no,
            })
        for match in _WIKILINK.finditer(line):
            contents = match.group(1).strip()
            target_raw = contents.split("|", 1)[0].strip()
            if not target_raw or target_raw.startswith("#"):
                continue
            links.append({
                "target_raw": target_raw,
                "target_norm": _normalise_target(target_raw),
                "link_type": "wikilink",
                "line_no": line_no,
            })
    return links


def safe_query(query: str) -> str:
    terms: list[str] = []
    for item in _SAFE_TOKEN.findall(query):
        if item.startswith('"') and item.endswith('"') and len(item) >= 2:
            value = item[1:-1].replace('""', '"')
        else:
            value = item.replace('"', "")
        if _SEARCHABLE.search(value):
            terms.append(f'"{value.replace(chr(34), chr(34) * 2)}"')
    return " ".join(terms)
