"""
Хранилище тем для генерации постов.
При первом запуске инициализируется из cfg.topics.
Все изменения сохраняются в data/topics.json.
"""

from __future__ import annotations

import json
import os


class TopicStore:
    def __init__(self, data_dir: str, initial_topics: list[str]) -> None:
        os.makedirs(data_dir, exist_ok=True)
        self._path = os.path.join(data_dir, "topics.json")
        self._topics: list[str] = []
        if os.path.exists(self._path):
            self._load()
        else:
            self._topics = list(initial_topics)
            self._save()

    # ------------------------------------------------------------------ #

    def _load(self) -> None:
        try:
            with open(self._path, encoding="utf-8") as f:
                self._topics = json.load(f)
        except Exception:
            pass

    def _save(self) -> None:
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._topics, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path)

    # ------------------------------------------------------------------ #
    #  Публичный API                                                       #
    # ------------------------------------------------------------------ #

    @property
    def topics(self) -> list[str]:
        return list(self._topics)

    def add(self, topic: str) -> bool:
        """Добавляет тему. False если уже существует."""
        topic = topic.strip()
        if not topic or topic in self._topics:
            return False
        self._topics.append(topic)
        self._save()
        return True

    def remove(self, index: int) -> str | None:
        """Удаляет тему по индексу. Возвращает удалённую тему или None."""
        if 0 <= index < len(self._topics):
            removed = self._topics.pop(index)
            self._save()
            return removed
        return None

    def count(self) -> int:
        return len(self._topics)
