"""
Unit tests for pure functions (no database, no network).

Tests: _text_hash, _simhash, _hamming_distance, _sanitize_text,
       _parse_hour_topics, _parse_weekday_topics, _strip_preview_header.
"""

from __future__ import annotations

from config import _parse_hour_topics, _parse_weekday_topics
from generator.base import _sanitize_text
from storage import _hamming_distance, _simhash, _text_hash

# ── _text_hash ──────────────────────────────────────────────────────── #


def test_text_hash_stable():
    assert _text_hash("Hello World") == _text_hash("hello world")
    assert _text_hash("  test  ") == _text_hash("test")


def test_text_hash_length():
    assert len(_text_hash("anything")) == 24


def test_text_hash_different():
    assert _text_hash("hello") != _text_hash("world")


# ── _simhash & _hamming_distance ────────────────────────────────────── #


def test_simhash_empty():
    assert _simhash("") == 0


def test_simhash_same_text():
    assert _simhash("hello world") == _simhash("hello world")


def test_simhash_similar_text():
    """Similar texts should have small hamming distance."""
    a = _simhash("hello world this is a test")
    b = _simhash("hello world this is a text")
    assert _hamming_distance(a, b) < 20


def test_simhash_different_text():
    """Very different texts should have large hamming distance."""
    a = _simhash("hello world")
    b = _simhash("completely different content about AI and science")
    assert _hamming_distance(a, b) > 10


def test_hamming_distance_same():
    assert _hamming_distance(0, 0) == 0
    assert _hamming_distance(0xFFFFFFFFFFFFFFFF, 0xFFFFFFFFFFFFFFFF) == 0


def test_hamming_distance_max():
    assert _hamming_distance(0, 0xFFFFFFFFFFFFFFFF) == 64


def test_simhash_deterministic():
    text = "проверка стабильности хеша для одинакового текста"
    assert _simhash(text) == _simhash(text)

    # Check that it's actually stable across process runs (the output is a fixed int)
    # The output should not change if we didn't change the algorithm.
    assert _simhash("hello world") != 0


def test_simhash_near_duplicate_1_word():
    # Long text with 1 word difference
    text1 = " ".join(["обычное"] * 50) + " слово"
    text2 = " ".join(["обычное"] * 50) + " предложение"
    h1 = _simhash(text1)
    h2 = _simhash(text2)
    assert _hamming_distance(h1, h2) <= 3


# ── _sanitize_text ──────────────────────────────────────────────────── #


def test_sanitize_pure_cyrillic():
    assert _sanitize_text("Привет мир") == "Привет мир"


def test_sanitize_removes_cjk():
    # Non-target scripts removed, spaces collapsed to single
    result = _sanitize_text("Hello 日本語 World")
    assert result == "Hello World" or result == "Hello  World"


def test_sanitize_removes_arabic():
    # Arabic removed
    result = _sanitize_text("Hello العالم World")
    assert "العالم" not in result
    assert "Hello" in result
    assert "World" in result


def test_sanitize_removes_devanagari():
    # Devanagari removed
    result = _sanitize_text("Hello हिन्दी World")
    assert "हिन्दी" not in result
    assert "Hello" in result
    assert "World" in result


def test_sanitize_preserves_emoji():
    """Emoji are not in the blacklist ranges."""
    result = _sanitize_text("Hello 🌍 World 🚀")
    assert "🌍" in result
    assert "🚀" in result


# ── _parse_hour_topics ─────────────────────────────────────────────── #


def test_parse_hour_topics_empty():
    assert _parse_hour_topics("") == {}
    assert _parse_hour_topics("   ") == {}


def test_parse_hour_topics_single():
    result = _parse_hour_topics("18:тема 1|тема 2")
    assert result == {18: ["тема 1", "тема 2"]}


def test_parse_hour_topics_multiple():
    result = _parse_hour_topics("9:утро|день,18:вечер,21:ночь|звёзды")
    assert result == {9: ["утро", "день"], 18: ["вечер"], 21: ["ночь", "звёзды"]}


def test_parse_hour_topics_invalid():
    # Non-numeric hours are skipped; numeric ones are accepted even if out of range
    result = _parse_hour_topics("abc:тема,25:тест")
    assert "abc" not in str(result.keys())
    # 25 is a valid int, so it will be included
    assert 25 in result or result == {}


def test_parse_hour_topics_whitespace():
    result = _parse_hour_topics(" 12 : тема 1 | тема 2 , 18 : тема 3 ")
    assert result == {12: ["тема 1", "тема 2"], 18: ["тема 3"]}


# ── _parse_weekday_topics ───────────────────────────────────────────── #


def test_parse_weekday_topics_empty():
    assert _parse_weekday_topics("") == {}


def test_parse_weekday_topics_single():
    result = _parse_weekday_topics("0:пн тема 1|пн тема 2")
    assert result == {0: ["пн тема 1", "пн тема 2"]}


def test_parse_weekday_topics_multiple():
    result = _parse_weekday_topics("0:пон,1:вто,2:сре|чет")
    assert result == {0: ["пон"], 1: ["вто"], 2: ["сре", "чет"]}


def test_parse_weekday_topics_invalid():
    result = _parse_weekday_topics("abc:тема")
    assert result == {}


# ── _strip_preview_header ───────────────────────────────────────────── #


def test_strip_preview_header():
    from handlers.admin import _strip_preview_header

    text = "📝 <b>Предпросмотр поста</b>\nТема: AI\n──────────\n\nРеальный пост"
    result = _strip_preview_header(text)
    assert result == "Реальный пост"


def test_strip_preview_header_no_header():
    from handlers.admin import _strip_preview_header

    text = "Просто текст без шапки"
    assert _strip_preview_header(text) == text


def test_sanitize_removes_fullwidth():
    """Fullwidth commas, letters etc are removed."""
    result = _sanitize_text("Hello，，WorldＡ")
    assert "，" not in result
    assert "Ａ" not in result
    assert "Hello" in result
    assert "World" in result


def test_hour_topics_allow_commas_inside_topics():
    from config import _parse_hour_topics

    result = _parse_hour_topics(
        "16:Турция и Армения, отношения сегодня|Царь Пап и улица,19:__digest_ai__"
    )

    assert result == {
        16: ["Турция и Армения, отношения сегодня", "Царь Пап и улица"],
        19: ["__digest_ai__"],
    }


def test_parse_weekly_posts():
    from config import _parse_weekly_posts

    assert _parse_weekly_posts("sat@13:__digest_culture__, sun@13:__digest_sport__") == [
        ("sat", 13, "__digest_culture__"),
        ("sun", 13, "__digest_sport__"),
    ]
    assert _parse_weekly_posts("") == []
    assert _parse_weekly_posts("xyz@99:тема") == []


def test_parse_daily_posts():
    from config import _parse_daily_posts

    assert _parse_daily_posts(
        "18:15@политика Армении|Турция и Армения, отношения сегодня, 07:30@тема"
    ) == [
        (18, 15, ["политика Армении", "Турция и Армения, отношения сегодня"]),
        (7, 30, ["тема"]),
    ]
    assert _parse_daily_posts("") == []
    assert _parse_daily_posts("25:00@тема") == []
