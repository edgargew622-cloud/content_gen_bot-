"""
Хранилище профилей каналов.
Каждый канал имеет свои настройки: темы, расписание, язык, стиль и т.д.
Данные хранятся в data/channels.json.
При первом запуске создаётся дефолтный профиль из основного Config.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field


@dataclass
class ChannelProfile:
    channel_id: str  # @channel или -100xxxx
    name: str  # отображаемое имя
    topics: list[str] = field(default_factory=list)
    schedule_hours: list[int] = field(default_factory=list)
    morning_hour: int = 4
    morning_minute: int = 30
    evening_hour: int = 21
    interval_minutes: int = 0
    language: str = "русский"
    style: str = "информационный"
    max_post_length: int = 900
    add_hashtags: bool = True
    add_emoji: bool = True
    extra_targets: list[str] = field(default_factory=list)
    weekday_topics: dict = field(default_factory=dict)
    hour_topics: dict = field(default_factory=dict)
    ai_footer: str = ""  # custom footer, default uses publisher's global

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ChannelProfile:
        # weekday_topics и hour_topics ключи могут быть строками из JSON -- приводим к int
        wt = data.get("weekday_topics", {})
        if wt:
            data["weekday_topics"] = {int(k): v for k, v in wt.items()}
        ht = data.get("hour_topics", {})
        if ht:
            data["hour_topics"] = {int(k): v for k, v in ht.items()}
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class ChannelStore:
    def __init__(self, data_dir: str) -> None:
        os.makedirs(data_dir, exist_ok=True)
        self._path = os.path.join(data_dir, "channels.json")
        self._profiles: dict[str, ChannelProfile] = {}
        if os.path.exists(self._path):
            self._load()

    # ------------------------------------------------------------------ #

    def _load(self) -> None:
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            self._profiles = {k: ChannelProfile.from_dict(v) for k, v in data.items()}
        except Exception:
            self._profiles = {}

    def _save(self) -> None:
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(
                {k: v.to_dict() for k, v in self._profiles.items()},
                f,
                ensure_ascii=False,
                indent=2,
            )
        os.replace(tmp, self._path)

    # ------------------------------------------------------------------ #
    #  Публичный API                                                       #
    # ------------------------------------------------------------------ #

    def ensure_default(self, cfg) -> None:
        """Создаёт дефолтный профиль из Config, если профилей ещё нет.
        Если профиль уже существует -- синхронизирует расписание из cfg
        (schedule_hours, morning_hour, morning_minute, evening_hour, hour_topics),
        чтобы изменения в .env подхватывались при следующем запуске.
        """
        if not self._profiles:
            default = ChannelProfile(
                channel_id=cfg.channel_id,
                name=cfg.channel_id,
                topics=list(cfg.topics),
                schedule_hours=list(cfg.schedule_hours),
                morning_hour=cfg.morning_hour,
                morning_minute=cfg.morning_minute,
                evening_hour=cfg.evening_hour,
                interval_minutes=cfg.interval_minutes,
                language=cfg.language,
                style=cfg.style,
                max_post_length=cfg.max_post_length,
                add_hashtags=cfg.add_hashtags,
                add_emoji=cfg.add_emoji,
                extra_targets=list(cfg.extra_targets),
                weekday_topics=dict(cfg.weekday_topics),
                hour_topics=dict(cfg.hour_topics),
            )
            self._profiles[default.channel_id] = default
            self._save()
        else:
            # Синхронизируем расписание из cfg для всех существующих профилей
            changed = False
            for profile in self._profiles.values():
                if (
                    profile.schedule_hours != list(cfg.schedule_hours)
                    or profile.morning_hour != cfg.morning_hour
                    or profile.morning_minute != cfg.morning_minute
                    or profile.evening_hour != cfg.evening_hour
                    or profile.hour_topics != dict(cfg.hour_topics)
                ):
                    profile.schedule_hours = list(cfg.schedule_hours)
                    profile.morning_hour = cfg.morning_hour
                    profile.morning_minute = cfg.morning_minute
                    profile.evening_hour = cfg.evening_hour
                    profile.hour_topics = dict(cfg.hour_topics)
                    changed = True
            if changed:
                self._save()

    @property
    def profiles(self) -> list[ChannelProfile]:
        return list(self._profiles.values())

    def get(self, channel_id: str) -> ChannelProfile | None:
        return self._profiles.get(channel_id)

    def add(self, profile: ChannelProfile) -> None:
        self._profiles[profile.channel_id] = profile
        self._save()

    def update(self, channel_id: str, **kwargs) -> bool:
        p = self._profiles.get(channel_id)
        if not p:
            return False
        for k, v in kwargs.items():
            if hasattr(p, k):
                setattr(p, k, v)
        self._save()
        return True

    def delete(self, channel_id: str) -> bool:
        if channel_id not in self._profiles:
            return False
        del self._profiles[channel_id]
        self._save()
        return True

    def count(self) -> int:
        return len(self._profiles)

    def first(self) -> ChannelProfile | None:
        return next(iter(self._profiles.values()), None)
