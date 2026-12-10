from nex.parse import extract_links, extract_title, is_binary, safe_query


def test_title_ignores_fenced_headings():
    text = "```md\n# not the title\n```\n# Actual title\n"
    assert extract_title(text, "note.md", ".md") == "Actual title"


def test_markdown_links_skip_code_and_external_targets():
    text = """[local](guide.md#start) ![image](image.png)
`[inline](hidden.md)` https://example.test
```md
[fenced](hidden-too.md)
```
[[wikilink|alias]] [web](https://example.test) [anchor](#section)
"""
    links = extract_links(text, ".md")
    assert [(link["target_raw"], link["link_type"]) for link in links] == [
        ("guide.md#start", "markdown"),
        ("wikilink", "wikilink"),
    ]
    assert links[0]["target_norm"] == "guide.md"


def test_safe_query_handles_operators_quotes_and_empty_punctuation():
    for query in ("c++", "foo-bar", '"unclosed', "NOT", "file.py"):
        assert safe_query(query)
    assert safe_query('"unclosed') == '"unclosed"'
    assert safe_query("---") == ""
    assert safe_query('""') == ""
    assert safe_query('"write ahead"') == '"write ahead"'


def test_binary_and_malformed_utf8_inputs_are_safe():
    assert is_binary(b"header\x00payload")
    assert not is_binary(b"\xff" * 8192)
