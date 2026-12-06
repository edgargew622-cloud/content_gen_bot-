"""Блог: разбор статьи и Markdown -> Telegraph."""

from __future__ import annotations

from generator.service import _parse_article
from telegraph_publisher import markdown_to_nodes

BODY = (
    "Вводный абзац о сути.\n\n## Раздел один\n\n"
    + "Текст раздела. " * 200
    + "\n\n## Выводы\n\nИтог."
)


def test_parse_article():
    raw = f"ЗАГОЛОВОК: «Городские сады»\nАНОНС: Коротко о статье.\nСТАТЬЯ:\n{BODY}"

    article = _parse_article(raw)

    assert article.title == "Городские сады"
    assert article.teaser == "Коротко о статье."
    assert article.body.startswith("Вводный абзац")


def test_parse_article_rejects_short_or_unstructured():
    assert _parse_article("ЗАГОЛОВОК: X\nАНОНС: Y\nСТАТЬЯ:\nКоротко.") is None
    assert _parse_article("Просто текст без структуры") is None


def test_markdown_to_nodes():
    md = (
        "Вступление с **жирным** и *курсивом*.\n\n"
        "## Заголовок\n\nАбзац [ссылка](https://example.com).\n\n"
        "- первый\n- второй\n\n> Цитата"
    )

    nodes = markdown_to_nodes(md)

    assert [n["tag"] for n in nodes] == ["p", "h3", "p", "ul", "blockquote"]
    assert nodes[0]["children"][1] == {"tag": "b", "children": ["жирным"]}
    assert nodes[0]["children"][3] == {"tag": "i", "children": ["курсивом"]}
    assert nodes[2]["children"][1]["attrs"] == {"href": "https://example.com"}
    assert [li["children"] for li in nodes[3]["children"]] == [["первый"], ["второй"]]
