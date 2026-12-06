"""Sanity-тесты для извлечённых admin-модулей (Задача 1.4)."""

from __future__ import annotations

from aiogram import Router

from config import Config
from generator import ContentGenerator
from prompt_store import PromptStore
from publisher import Publisher
from storage import PostStorage
from topic_store import TopicStore

# ── preview ─────────────────────────────────────────────────────────── #


def test_register_preview_callable():
    """register_preview — функция, принимает Router + зависимости."""
    from handlers.admin_modules.preview import register_preview

    r = Router()
    register_preview(
        r,
        Config.__new__(Config),
        ContentGenerator.__new__(ContentGenerator),
        PostStorage.__new__(PostStorage),
    )
    # Если не упало — маршруты зарегистрированы


# ── publish ─────────────────────────────────────────────────────────── #


def test_register_publish_callable():
    """register_publish — функция, принимает Router + зависимости."""
    from handlers.admin_modules.publish import register_publish

    r = Router()
    register_publish(
        r, Config.__new__(Config), Publisher.__new__(Publisher), PostStorage.__new__(PostStorage)
    )


# ── generate ────────────────────────────────────────────────────────── #


def test_register_generate_callable():
    """register_generate — функция, принимает Router + зависимости."""
    from handlers.admin_modules.generate import register_generate

    r = Router()
    register_generate(
        r,
        Config.__new__(Config),
        ContentGenerator.__new__(ContentGenerator),
        PostStorage.__new__(PostStorage),
    )


# ── edit ────────────────────────────────────────────────────────────── #


def test_register_edit_callable():
    """register_edit — функция, принимает Router + зависимости."""
    from handlers.admin_modules.edit import register_edit

    r = Router()
    register_edit(r, Config.__new__(Config), PostStorage.__new__(PostStorage))


# ── schedule ────────────────────────────────────────────────────────── #


def test_register_schedule_callable():
    """register_schedule — функция, принимает Router + зависимости."""
    from handlers.admin_modules.schedule import register_schedule

    r = Router()
    register_schedule(r, Config.__new__(Config), PostStorage.__new__(PostStorage))


# ── prompts ─────────────────────────────────────────────────────────── #


def test_register_prompts_callable():
    """register_prompts — функция, принимает Router + зависимости."""
    from handlers.admin_modules.prompts import register_prompts

    r = Router()
    register_prompts(
        r,
        Config.__new__(Config),
        ContentGenerator.__new__(ContentGenerator),
        PromptStore.__new__(PromptStore),
        PostStorage.__new__(PostStorage),
    )


# ── smart_topic ─────────────────────────────────────────────────────── #


def test_register_smart_topic_callable():
    """register_smart_topic — функция, принимает Router + зависимости."""
    from handlers.admin_modules.smart_topic import register_smart_topic

    r = Router()
    register_smart_topic(
        r, Config.__new__(Config), PostStorage.__new__(PostStorage), TopicStore.__new__(TopicStore)
    )
