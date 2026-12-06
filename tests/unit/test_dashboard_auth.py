"""Tests for dashboard authentication."""

from __future__ import annotations

import base64

from aiohttp.test_utils import make_mocked_request

import dashboard
from dashboard import _check_auth


def test_auth_no_token(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "")
    req = make_mocked_request("GET", "/")
    assert _check_auth(req) is False


def test_auth_valid_header(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "secret123")
    req = make_mocked_request("GET", "/", headers={"X-Dashboard-Token": "secret123"})
    assert _check_auth(req) is True


def test_auth_invalid_header(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "secret123")
    req = make_mocked_request("GET", "/", headers={"X-Dashboard-Token": "wrong"})
    assert _check_auth(req) is False


def test_auth_non_ascii_header(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "secret123")
    # This should return False and not throw TypeError
    req = make_mocked_request("GET", "/", headers={"X-Dashboard-Token": "секрет"})
    assert _check_auth(req) is False


def test_auth_valid_basic(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "secret123")
    auth_str = base64.b64encode(b"user:secret123").decode("utf-8")
    req = make_mocked_request("GET", "/", headers={"Authorization": f"Basic {auth_str}"})
    assert _check_auth(req) is True


def test_auth_invalid_basic_password(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "secret123")
    auth_str = base64.b64encode(b"user:wrong").decode("utf-8")
    req = make_mocked_request("GET", "/", headers={"Authorization": f"Basic {auth_str}"})
    assert _check_auth(req) is False


def test_auth_invalid_basic_base64(monkeypatch):
    monkeypatch.setattr(dashboard, "_DASHBOARD_TOKEN", "secret123")
    req = make_mocked_request("GET", "/", headers={"Authorization": "Basic !@#$"})
    # Should not throw exception, should return False
    assert _check_auth(req) is False
