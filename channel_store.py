"""
Хранилище профилей каналов.
Каждый канал имеет свои настройки: темы, расписание, язык, стиль и т.д.
Данные хранятся в data/channels.json.
При первом запуске создаётся дефолтный профиль из основного Config.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field

logger = logging.getLogger(__name__)


class ChannelStoreError(RuntimeError):
    """The channel file cannot safely be read or changed."""


@dataclass
class ChannelProfile:
    channel_id: str  # @channel или -100xxxx
    name: str  # отображаемое имя
    topics: list[str] = field(default_factory=list)
    schedule_hours: list[int] = field(default_factory=list)
    morning_hour: int = -1
    morning_minute: int = 30
    evening_hour: int = -1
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
        data = {key: value for key, value in data.items() if key in cls.__dataclass_fields__}
        for key in ("channel_id", "name", "language", "style", "ai_footer"):
            if key in data and not isinstance(data[key], str):
                raise ValueError(f"{key} must be a string")
        for key in ("topics", "extra_targets"):
            if key in data and (
                not isinstance(data[key], list)
                or not all(isinstance(item, str) for item in data[key])
            ):
                raise ValueError(f"{key} must be a list of strings")
        if "schedule_hours" in data and (
            not isinstance(data["schedule_hours"], list)
            or not all(type(hour) is int and 0 <= hour <= 23 for hour in data["schedule_hours"])
        ):
            raise ValueError("schedule_hours must be a list of UTC hours")
        for key, low, high in (
            ("morning_hour", -1, 23),
            ("evening_hour", -1, 23),
            ("morning_minute", 0, 59),
            ("interval_minutes", None, None),
            ("max_post_length", 1, None),
        ):
            if key in data:
                value = data[key]
                if (
                    type(value) is not int
                    or (low is not None and value < low)
                    or (high is not None and value > high)
                ):
                    raise ValueError(f"Invalid value for {key}")
        for key, limit in (("weekday_topics", 6), ("hour_topics", 23)):
            if key not in data:
                continue
            if not isinstance(data[key], dict):
                raise ValueError(f"{key} must be a mapping")
            entries = {int(slot): topics for slot, topics in data[key].items()}
            if any(
                not 0 <= slot <= limit
                or not isinstance(topics, list)
                or not all(isinstance(topic, str) for topic in topics)
                for slot, topics in entries.items()
            ):
                raise ValueError(f"Invalid entries in {key}")
            data[key] = entries
        return cls(**data)


class ChannelStore:
    def __init__(self, data_dir: str) -> None:
        self._data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self._path = os.path.join(data_dir, "channels.json")
        self._profiles: dict[str, ChannelProfile] = {}
        with self._lock():
            self._refresh(self._read())

    @contextmanager
    def _lock(self) -> Iterator[None]:
        # This file stays in place. Locking channels.json itself would lock the old
        # inode after os.replace() and would not protect the new file.
        with open(self._path + ".lock", "a+b") as lock:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield

    def _read(self) -> dict:
        try:
            with open(self._path, encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ChannelStoreError(
                f"Cannot read channel profiles from {self._path}: {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise ChannelStoreError(f"Expected a JSON object in {self._path}")
        return data

    def _refresh(self, data: dict, added: ChannelProfile | None = None) -> None:
        profiles = {}
        for channel_id, value in data.items():
            try:
                parsed = ChannelProfile.from_dict(value)
                if not channel_id or parsed.channel_id != channel_id:
                    raise ValueError("channel_id does not match the entry key")
            except (TypeError, ValueError, AttributeError) as exc:
                logger.warning("Skipping invalid channel profile %r: %s", channel_id, exc)
                continue
            # The scheduler keeps a reference to the active profile in this process.
            profile = (
                added
                if added and added.channel_id == channel_id
                else self._profiles.get(channel_id)
            )
            if profile is not None:
                vars(profile).update(vars(parsed))
            profiles[channel_id] = parsed if profile is None else profile
        self._profiles = profiles

    def _persist(self, data: dict, added: ChannelProfile | None = None) -> None:
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._data_dir,
                prefix="channels.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temp_path = file.name
                json.dump(data, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp_path, self._path)
            temp_path = None
        finally:
            if temp_path is not None:
                os.unlink(temp_path)
        self._refresh(data, added)

    def ensure_default(self, cfg) -> None:
        """Create a profile only for an empty store and sync the primary schedule."""
        with self._lock():
            data = self._read()
            if not data:
                profile = ChannelProfile(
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
                self._persist({profile.channel_id: profile.to_dict()}, profile)
                return

            self._refresh(data)
            profile = self._profiles.get(cfg.channel_id)
            if profile is None:
                return
            schedule = {
                "schedule_hours": list(cfg.schedule_hours),
                "morning_hour": cfg.morning_hour,
                "morning_minute": cfg.morning_minute,
                "evening_hour": cfg.evening_hour,
                "hour_topics": dict(cfg.hour_topics),
            }
            if any(getattr(profile, key) != value for key, value in schedule.items()):
                data[profile.channel_id] = {**data[profile.channel_id], **schedule}
                self._persist(data)

    @property
    def profiles(self) -> list[ChannelProfile]:
        return list(self._profiles.values())

    def get(self, channel_id: str) -> ChannelProfile | None:
        return self._profiles.get(channel_id)

    def add(self, profile: ChannelProfile) -> None:
        with self._lock():
            data = self._read()
            value = profile.to_dict()
            ChannelProfile.from_dict(value)
            data[profile.channel_id] = value
            self._persist(data, profile)

    def update(self, channel_id: str, **kwargs) -> bool:
        with self._lock():
            data = self._read()
            value = data.get(channel_id)
            if not isinstance(value, dict) or value.get("channel_id") != channel_id:
                return False
            changes = {
                key: value
                for key, value in kwargs.items()
                if key != "channel_id" and key in ChannelProfile.__dataclass_fields__
            }
            updated = {**value, **changes}
            ChannelProfile.from_dict(updated)
            data[channel_id] = updated
            self._persist(data)
            return True

    def delete(self, channel_id: str) -> bool:
        with self._lock():
            data = self._read()
            if channel_id not in data:
                return False
            del data[channel_id]
            self._persist(data)
            return True

    def count(self) -> int:
        return len(self._profiles)

    def first(self) -> ChannelProfile | None:
        return next(iter(self._profiles.values()), None)
