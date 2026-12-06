"""
Тесты TopicStore и PromptStore.
"""

import pytest

from prompt_store import PromptStore
from topic_store import TopicStore

# ─────────────────────────────────────────────────── TopicStore ─── #


@pytest.fixture
def topic_store(tmp_path):
    return TopicStore(str(tmp_path), ["Тема A", "Тема B", "Тема C"])


def test_initial_topics(topic_store):
    assert topic_store.count() == 3
    assert "Тема A" in topic_store.topics


def test_add_topic(topic_store):
    result = topic_store.add("Новая тема")
    assert result is True
    assert topic_store.count() == 4


def test_add_duplicate(topic_store):
    result = topic_store.add("Тема A")
    assert result is False
    assert topic_store.count() == 3


def test_add_empty(topic_store):
    result = topic_store.add("   ")
    assert result is False


def test_remove_topic(topic_store):
    removed = topic_store.remove(0)
    assert removed == "Тема A"
    assert topic_store.count() == 2


def test_remove_out_of_range(topic_store):
    removed = topic_store.remove(99)
    assert removed is None
    assert topic_store.count() == 3


def test_topics_persists(tmp_path):
    s1 = TopicStore(str(tmp_path), ["X", "Y"])
    s1.add("Z")
    s2 = TopicStore(str(tmp_path), ["ignored"])  # на диске уже есть topics.json
    assert "Z" in s2.topics
    assert "ignored" not in s2.topics


def test_remove_persists(tmp_path):
    s1 = TopicStore(str(tmp_path), ["A", "B", "C"])
    s1.remove(1)  # удаляем "B"
    s2 = TopicStore(str(tmp_path), [])
    assert "B" not in s2.topics
    assert s2.count() == 2


# ─────────────────────────────────────────────────── PromptStore ── #


@pytest.fixture
def prompt_store(tmp_path):
    return PromptStore(str(tmp_path))


def test_get_default(prompt_store):
    assert prompt_store.get("standard") is None


def test_is_custom_false(prompt_store):
    assert prompt_store.is_custom("standard") is False


def test_set_and_get(prompt_store):
    prompt_store.set("standard", "Мой кастомный промпт")
    assert prompt_store.get("standard") == "Мой кастомный промпт"
    assert prompt_store.is_custom("standard") is True


def test_reset(prompt_store):
    prompt_store.set("armenia", "Кастомный Armenia")
    prompt_store.reset("armenia")
    assert prompt_store.get("armenia") is None
    assert prompt_store.is_custom("armenia") is False


def test_prompt_persists(tmp_path):
    s1 = PromptStore(str(tmp_path))
    s1.set("morning", "Доброе утро!")
    s2 = PromptStore(str(tmp_path))
    assert s2.get("morning") == "Доброе утро!"


def test_unknown_key(prompt_store):
    assert prompt_store.get("nonexistent") is None
    assert prompt_store.is_custom("nonexistent") is False
