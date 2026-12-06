"""
Хранилище кастомных промптов -- переопределяют системные шаблоны генератора.
Данные сохраняются в data/prompts.json.
"""

from __future__ import annotations

import json
import os

# Человекочитаемые названия промптов (key -> label)
PROMPT_NAMES: dict[str, str] = {
    "standard": "📝 Стандартный",
    "armenia": "🇦🇲 Армения",
    "morning": "🌅 Утренний",
    "evening": "🌙 Вечерний",
    "digest": "📰 Дайджест",
}


class PromptStore:
    def __init__(self, data_dir: str) -> None:
        os.makedirs(data_dir, exist_ok=True)
        self._path = os.path.join(data_dir, "prompts.json")
        self._data: dict[str, str | None] = dict.fromkeys(PROMPT_NAMES)
        self._load()

    # ------------------------------------------------------------------ #

    def _load(self) -> None:
        if os.path.exists(self._path):
            try:
                with open(self._path, encoding="utf-8") as f:
                    self._data.update(json.load(f))
            except Exception:
                pass

    def _save(self) -> None:
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path)

    # ------------------------------------------------------------------ #
    #  Публичный API                                                       #
    # ------------------------------------------------------------------ #

    def get(self, name: str) -> str | None:
        """Кастомный промпт или None -- тогда используется дефолт."""
        return self._data.get(name)

    def set(self, name: str, text: str) -> None:
        self._data[name] = text
        self._save()

    def reset(self, name: str) -> None:
        self._data[name] = None
        self._save()

    def is_custom(self, name: str) -> bool:
        return bool(self._data.get(name))
