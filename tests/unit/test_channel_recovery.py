"""Regression tests for channel file recovery and concurrent updates."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from channel_store import ChannelProfile, ChannelStore, ChannelStoreError


@pytest.mark.parametrize("content", ["broken json", "[]"])
def test_corrupt_file_is_left_intact(tmp_path, content):
    path = tmp_path / "channels.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ChannelStoreError):
        ChannelStore(str(tmp_path))
    assert path.read_text(encoding="utf-8") == content


def test_bad_entry_and_unknown_fields_survive_updates(tmp_path):
    path = tmp_path / "channels.json"
    data = {
        "@good": {"channel_id": "@good", "name": "Good", "unknown": 123},
        "@bad": {"channel_id": "@bad", "name": "Bad", "schedule_hours": ["wrong"]},
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    store = ChannelStore(str(tmp_path))
    assert [profile.channel_id for profile in store.profiles] == ["@good"]
    assert store.update("@good", name="Updated")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["@bad"] == data["@bad"]
    assert saved["@good"]["unknown"] == 123


def test_two_writers_preserve_both_additions(tmp_path):
    a, b = [ChannelStore(str(tmp_path)) for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(a.add, ChannelProfile("@a", "A"))
        second = pool.submit(b.add, ChannelProfile("@b", "B"))
        first.result()
        second.result()
    assert {profile.channel_id for profile in ChannelStore(str(tmp_path)).profiles} == {"@a", "@b"}


def test_failed_write_preserves_file_and_live_profile(tmp_path, monkeypatch):
    store = ChannelStore(str(tmp_path))
    profile = ChannelProfile("@a", "Old")
    store.add(profile)

    def fail(*args):
        raise OSError("test write failure")

    monkeypatch.setattr("channel_store.os.replace", fail)
    with pytest.raises(OSError):
        store.update("@a", name="New")
    assert store.get("@a") is profile
    assert profile.name == "Old"
    assert ChannelStore(str(tmp_path)).get("@a").name == "Old"
    assert not list(tmp_path.glob("*.tmp"))
