"""Проверка текста поста перед публикацией."""

from __future__ import annotations

import pytest

from generator.postcheck import (
    check_image,
    finalize_post,
    fit_message_limit,
    remove_meta,
    strip_tags,
    to_telegram_html,
    visible_length,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "🚔 **Кабардино-Балкария.** Конвоир погиб.",
            "🚔 <b>Кабардино-Балкария.</b> Конвоир погиб.",
        ),
        ("### Главное за день", "<b>Главное за день</b>"),
        ("Это *важно* знать", "Это <i>важно</i> знать"),
        ("Модель `gpt-6-luna`", "Модель <code>gpt-6-luna</code>"),
        ("Рост 5 < 7 & цены > нуля", "Рост 5 &lt; 7 &amp; цены &gt; нуля"),
        ("Уже <b>жирный</b> и &amp; ок", "Уже <b>жирный</b> и &amp; ок"),
        ("* пункт списка\n* второй", "* пункт списка\n* второй"),
        ("#Армения #ИИ", "#Армения #ИИ"),
    ],
)
def test_to_telegram_html(raw, expected):
    assert to_telegram_html(raw) == expected


def test_unbalanced_tags_are_dropped():
    result = to_telegram_html("Текст <b>без закрытия и <i>ещё</b>")
    assert "<b>" not in result and "<i>" not in result
    assert "Текст" in result


def test_remove_meta_lines():
    raw = "Вот пост:\n\n🤖 Текст поста.\n\n(812 символов)"
    assert remove_meta(raw) == "🤖 Текст поста."


def test_finalize_keeps_normal_post_unchanged():
    post = "🤖 ИИ в медицине.\n\nНовые модели помогают врачам.\n\n#ИИ #медицина"
    assert finalize_post(post) == post


def test_visible_length_ignores_tags():
    assert visible_length("<b>абв</b> &amp;") == 5
    assert strip_tags("<b>a</b> &lt;b&gt;") == "a <b>"


def test_fit_message_limit_cuts_on_sentence():
    text = "Предложение номер один. " * 300
    result = fit_message_limit(text, limit=1000)
    assert len(result) <= 1000
    assert result.endswith(".")


def test_check_image():
    check_image(b"\xff\xd8\xff" + b"\0" * 20_000)
    check_image(b"\x89PNG\r\n\x1a\n" + b"\0" * 20_000)
    with pytest.raises(ValueError, match="not an image"):
        check_image(b'{"error": "rate limit"}' + b" " * 20_000)
    with pytest.raises(ValueError, match="out of range"):
        check_image(b"\xff\xd8\xff" + b"\0" * 100)


def _generator(max_len=900):
    from unittest.mock import AsyncMock, MagicMock, patch

    from generator import ContentGenerator

    cfg = MagicMock()
    cfg.deepseek_api_key = "ds"
    cfg.openai_api_key = cfg.openrouter_api_key = ""
    cfg.max_post_length = max_len
    with patch("generator.service.make_client", return_value=AsyncMock()):
        return ContentGenerator(cfg)


@pytest.mark.asyncio
async def test_long_post_is_shortened(monkeypatch):
    from generator import GeneratedPost, service

    short = "Короткий пост. " * 40  # ~600
    calls = []

    async def fake_fallback(messages, *providers):
        calls.append(messages)
        return short, 50, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", fake_fallback)
    post = GeneratedPost(topic="AI", text="Длинный **пост**. " * 100, tokens_used=10)

    result = await _generator()._check_post(post)

    assert len(calls) == 1
    assert "Сократи пост примерно до 900 символов" in calls[0][1]["content"]
    assert result.text == short.strip()
    assert result.tokens_used == 60


@pytest.mark.asyncio
async def test_post_within_tolerance_is_not_shortened(monkeypatch):
    from generator import GeneratedPost, service

    async def must_not_call(*args):
        raise AssertionError("no shortening expected")

    monkeypatch.setattr(service, "call_with_fallback", must_not_call)
    post = GeneratedPost(topic="AI", text="а" * 1100, tokens_used=10)  # 1100 < 900 * 1.25

    result = await _generator()._check_post(post)

    assert result.text == "а" * 1100


@pytest.mark.asyncio
async def test_over_shortened_post_is_rejected(monkeypatch):
    """Модель «сократила» 2000 символов до одной фразы -- оставляем оригинал."""
    from generator import GeneratedPost, service

    async def fake_fallback(messages, *providers):
        return "Одна фраза.", 10, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", fake_fallback)
    original = "Длинный пост. " * 150

    result = await _generator()._check_post(GeneratedPost(topic="AI", text=original))

    assert result.text == original.strip()


def test_mixed_script_hashtag_removed():
    text = "Пост.\n\n#Армения #экономика #Давоos #AI #ИИ"
    assert remove_meta(text) == "Пост.\n\n#Армения #экономика #AI #ИИ"


# ── Подпись к фото: пост должен влезть в 1024 символа ─────────────── #


@pytest.mark.asyncio
async def test_fit_caption_keeps_short_text():
    gen = _generator()
    text = "Короткий пост."
    assert await gen.fit_caption(text, 980) == text


@pytest.mark.asyncio
async def test_fit_caption_shortens_long_text(monkeypatch):
    from generator import service

    short = "Сжатый пост. " * 60  # ~780

    async def fake(messages, *providers):
        assert "подпись к фото" in messages[1]["content"]
        return short, 20, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", fake)

    result = await _generator().fit_caption("Длинный пост. " * 90, 980)

    assert result == short.strip()


@pytest.mark.asyncio
async def test_fit_caption_rejects_bad_result_and_keeps_original(monkeypatch):
    from generator import service

    async def fake(messages, *providers):
        return "Слишком коротко.", 5, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", fake)
    original = "Длинный пост. " * 90

    assert await _generator().fit_caption(original, 980) == original


def test_caption_budget_accounts_for_footer():
    from publisher import caption_budget

    assert caption_budget() == 1024 - len("\n\n✨ Контент сгенерирован с помощью AI")


@pytest.mark.asyncio
async def test_preview_with_image_is_single_message():
    from unittest.mock import AsyncMock, MagicMock

    from generator import GeneratedPost
    from handlers.helpers import send_post_with_image

    message = MagicMock()
    message.answer = AsyncMock()
    message.answer_photo = AsyncMock()
    post = GeneratedPost(topic="Мир и Армения", text="🌍 <b>Заголовок</b>\n\nТекст.")

    await send_post_with_image(message, post, b"img", reply_markup="kb")

    message.answer_photo.assert_awaited_once()
    kwargs = message.answer_photo.call_args.kwargs
    assert kwargs["caption"] == post.text and kwargs["reply_markup"] == "kb"
    message.answer.assert_not_called()


def test_trim_paragraphs_keeps_lead_conclusion_and_tags():
    from generator.postcheck import trim_paragraphs

    text = "\n\n".join(
        [
            "🌍 Заголовок и суть.",
            "Деталь 1. " * 30,
            "Деталь 2. " * 30,
            "👀 Что дальше.",
            "#Тег #Два",
        ]
    )

    result = trim_paragraphs(text, 400)

    assert result.startswith("🌍 Заголовок и суть.")
    assert "👀 Что дальше." in result and result.endswith("#Тег #Два")
    assert "Деталь 2." not in result  # убран абзац из середины
    assert len(result) <= 400


@pytest.mark.asyncio
async def test_fit_caption_trims_when_model_overshoots(monkeypatch):
    from generator import service

    paras = ["🌍 Заголовок.", "А. " * 150, "Б. " * 150, "В. " * 100, "👀 Дальше.", "#Тег"]
    long_text = "\n\n".join(paras)

    async def overshoot(messages, *providers):
        return long_text, 10, "deepseek"  # модель «не сократила»

    monkeypatch.setattr(service, "call_with_fallback", overshoot)

    result = await _generator().fit_caption(long_text, 980)

    assert len(result) <= 980
    assert result.startswith("🌍 Заголовок.") and result.endswith("#Тег")


@pytest.mark.asyncio
async def test_check_post_trims_paragraphs_when_model_fails_to_shorten(monkeypatch):
    from generator import GeneratedPost, service

    long_text = "\n\n".join(["🤖 Заголовок.", "А. " * 200, "Б. " * 200, "Вывод.", "#ИИ"])

    async def unchanged(messages, *providers):
        return long_text, 10, "deepseek"

    monkeypatch.setattr(service, "call_with_fallback", unchanged)

    result = await _generator()._check_post(GeneratedPost(topic="AI", text=long_text))

    assert len(result.text) <= 900 * 1.25
    assert result.text.startswith("🤖 Заголовок.") and result.text.endswith("#ИИ")
