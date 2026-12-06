"""Проверка и чистка текста поста перед публикацией.

Посты уходят в Telegram с parse_mode=HTML. Модели иногда пишут Markdown
(**жирный**, ### заголовок) -- в канале это видно звёздочками и решётками, а
одиночные «<» или «&» Telegram вообще отклоняет («can't parse entities»).
"""

from __future__ import annotations

import html
import re

# Теги, которые понимает Telegram HTML (без атрибутов, кроме <a href>)
_SIMPLE_TAGS = (
    "b",
    "strong",
    "i",
    "em",
    "u",
    "ins",
    "s",
    "strike",
    "del",
    "code",
    "pre",
    "blockquote",
    "tg-spoiler",
)
_TAG_RE = re.compile(
    r"<(/?)(" + "|".join(_SIMPLE_TAGS) + r")>|<a href=\"[^\"<>]+\">|</a>",
    re.IGNORECASE,
)
_ENTITY_RE = re.compile(r"&(amp|lt|gt|quot|#\d+|#x[0-9a-fA-F]+);")

_MD_RULES = (
    (re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.MULTILINE), r"<b>\1</b>"),
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*"), r"<b>\1</b>"),
    (re.compile(r"__(?=\S)(.+?)(?<=\S)__"), r"<b>\1</b>"),
    # *курсив*, но не маркер списка «* пункт» в начале строки
    (re.compile(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])"), r"<i>\1</i>"),
    (re.compile(r"`([^`\n]+)`"), r"<code>\1</code>"),
    (re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)"), r'<a href="\2">\1</a>'),
)

# Служебные строки, которые модель иногда добавляет к посту
_META_FIRST_LINE_RE = re.compile(
    r"^\s*(вот|конечно|готово|ниже|пост|текст поста)\b[^\n]{0,60}:\s*$", re.IGNORECASE
)
_META_LINE_RE = re.compile(
    r"^\s*\(?\s*(\d+\s*символ\w*|символов:\s*\d+|длина:\s*\d+[^\n]*)\s*\)?\s*$",
    re.IGNORECASE | re.MULTILINE,
)

TELEGRAM_MESSAGE_LIMIT = 4096
TELEGRAM_CAPTION_LIMIT = 1024  # подпись к фото: длиннее -- фото и текст уходят отдельно


def _escape_outside_tags(text: str) -> str:
    """Экранировать <, >, & везде, кроме разрешённых тегов и готовых сущностей."""
    out: list[str] = []
    pos = 0
    for m in _TAG_RE.finditer(text):
        out.append(_escape_plain(text[pos : m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_escape_plain(text[pos:]))
    return "".join(out)


def _escape_plain(chunk: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in _ENTITY_RE.finditer(chunk):
        parts.append(html.escape(chunk[pos : m.start()], quote=False))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(html.escape(chunk[pos:], quote=False))
    return "".join(parts)


def _tags_balanced(text: str) -> bool:
    stack: list[str] = []
    for m in _TAG_RE.finditer(text):
        token = m.group(0).lower()
        if token.startswith("<a "):
            stack.append("a")
        elif token == "</a>":
            if not stack or stack.pop() != "a":
                return False
        elif m.group(1):
            if not stack or stack.pop() != m.group(2).lower():
                return False
        else:
            stack.append(m.group(2).lower())
    return not stack


def strip_tags(text: str) -> str:
    """HTML поста -> простой текст (для повторной отправки без разметки)."""
    return html.unescape(_TAG_RE.sub("", text))


def to_telegram_html(text: str) -> str:
    """Markdown -> Telegram HTML, экранирование лишних <>&; при кривых тегах -- без тегов."""
    for pattern, repl in _MD_RULES:
        text = pattern.sub(repl, text)
    text = _escape_outside_tags(text)
    if not _tags_balanced(text):
        text = html.escape(strip_tags(text), quote=False)
    return text


# #Давоos -- модель склеила кириллицу с латиницей; такой хэштег выглядит как опечатка
_MIXED_HASHTAG_RE = re.compile(r"\s*#(?=\w*[а-яё])(?=\w*[a-z])\w+", re.IGNORECASE)


def remove_meta(text: str) -> str:
    lines = text.strip().split("\n")
    if lines and _META_FIRST_LINE_RE.match(lines[0]):
        lines = lines[1:]
    text = "\n".join(lines)
    text = _META_LINE_RE.sub("", text)
    text = _MIXED_HASHTAG_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def visible_length(text: str) -> int:
    """Длина так, как её увидит читатель (без тегов и сущностей)."""
    return len(strip_tags(text))


def finalize_post(text: str) -> str:
    """Чистка текста от модели: служебные строки, Markdown, экранирование."""
    return to_telegram_html(remove_meta(text))


def trim_paragraphs(text: str, budget: int) -> str:
    """Убирать абзацы из середины, пока пост не влезет в budget видимых символов.

    Остаются первый абзац (заголовок/суть), последний смысловой абзац (вывод, «что дальше»)
    и строка хэштегов. Если и так не влезает -- возвращаем как получилось.
    """
    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    tags = paras.pop() if paras and paras[-1].lstrip().startswith("#") else None

    def joined() -> str:
        return "\n\n".join(paras + ([tags] if tags else []))

    while visible_length(joined()) > budget and len(paras) > 2:
        paras.pop(-2)  # предпоследний смысловой абзац -- детали анализа
    return joined()


def fit_message_limit(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> str:
    """Последняя страховка от лимита Telegram: обрезать по границе абзаца/предложения."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("\n\n", ". ", "! ", "? ", "\n"):
        idx = cut.rfind(sep)
        if idx > limit // 2:
            cut = cut[: idx + 1]
            break
    plain = strip_tags(cut).strip()  # теги могли разрезаться -- отдаём без разметки
    return html.escape(plain, quote=False)


_IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF", b"GIF8")
MIN_IMAGE_BYTES = 10 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # лимит Telegram для sendPhoto


def check_image(data: bytes) -> None:
    """Raise ValueError, если это не картинка или размер вне лимитов Telegram."""
    if not data.startswith(_IMAGE_SIGNATURES):
        raise ValueError(f"not an image (first bytes {data[:8]!r})")
    if data.startswith(b"RIFF") and data[8:12] != b"WEBP":
        raise ValueError("RIFF but not WEBP")
    if not MIN_IMAGE_BYTES <= len(data) <= MAX_IMAGE_BYTES:
        raise ValueError(f"image size {len(data)} bytes is out of range")
