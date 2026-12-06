"""
Веб-дашборд аналитики для Content-Gen Bot.
Маршруты подключаются к существующему aiohttp-приложению через setup_dashboard().
"""

from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from aiohttp import web

from handlers.helpers import ai_label

if TYPE_CHECKING:
    from scheduler import MultiScheduler
    from storage import PostStorage

# ─────────────────────────────────────────────────────────────────────────────
# HTML-шаблон дашборда (загружается из файла, кэшируется при первом чтении)
# ─────────────────────────────────────────────────────────────────────────────
_HTML: str | None = None


def _load_html() -> str:
    """Загружает HTML-шаблон из templates/dashboard.html, кэширует."""
    global _HTML
    if _HTML is None:
        _path = Path(__file__).parent / "templates" / "dashboard.html"
        _HTML = _path.read_text(encoding="utf-8")
    return _HTML


# ─────────────────────────────────────────────────────────────────────────────
# Auth middleware
# ─────────────────────────────────────────────────────────────────────────────

_DASHBOARD_TOKEN = os.getenv("DASHBOARD_TOKEN", "")


def _check_auth(request: web.Request) -> bool:
    """Проверяет Basic Auth или token в заголовке X-Dashboard-Token."""
    if not _DASHBOARD_TOKEN:
        return False

    expected_bytes = _DASHBOARD_TOKEN.encode("utf-8")

    token = request.headers.get("X-Dashboard-Token", "")
    try:
        if hmac.compare_digest(token.encode("utf-8"), expected_bytes):
            return True
    except Exception:
        pass

    # Basic Auth: base64(user:pass), где pass == DASHBOARD_TOKEN
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Basic "):
        import base64

        try:
            decoded = base64.b64decode(auth[6:]).decode("utf-8")
            _, _, password = decoded.partition(":")
            if hmac.compare_digest(password.encode("utf-8"), expected_bytes):
                return True
        except Exception:
            pass
    return False


@web.middleware
async def _auth_middleware(request: web.Request, handler):
    """Middleware: проверяет авторизацию для всех маршрутов дашборда."""
    path = request.path
    # /health и /metrics -- без авторизации
    if path in ("/health", "/metrics"):
        return await handler(request)
    if not _DASHBOARD_TOKEN:
        raise web.HTTPNotFound()
    if not _check_auth(request):
        return web.json_response(
            {"ok": False, "error": "Unauthorized. Set X-Dashboard-Token header or use Basic Auth."},
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="Content-Gen Bot"'},
        )
    return await handler(request)


# ─────────────────────────────────────────────────────────────────────────────
# API-хэндлеры
# ─────────────────────────────────────────────────────────────────────────────


def setup_dashboard(
    app: web.Application,
    cfg,
    storage: PostStorage,
    scheduler: MultiScheduler,
    started_at: datetime,
) -> None:
    """Регистрирует маршруты дашборда в существующем aiohttp-приложении."""
    # Подключаем auth middleware (не дублируем, если уже есть)
    if _auth_middleware not in app.middlewares:
        app.middlewares.append(_auth_middleware)

    async def _index(request: web.Request) -> web.Response:
        return web.Response(text=_load_html(), content_type="text/html", charset="utf-8")

    async def _api_stats(request: web.Request) -> web.Response:
        a = await storage.get_analytics(days=7)
        uptime_h = int((datetime.now(timezone.utc) - started_at).total_seconds() / 3600)
        return web.json_response(
            {
                "ok": True,
                "data": {
                    "posts_total": await storage.total(),
                    "today": a.get("today_count", 0),
                    "week": a.get("week_count", 0),
                    "uptime_hours": uptime_h,
                    "paused": storage.paused,
                    "scheduler_running": scheduler.is_running,
                    "queue_pending": storage.scheduled_count(),
                },
            }
        )

    async def _api_formats(request: web.Request) -> web.Response:
        rows = await storage.format_analytics(days=30)
        return web.json_response({"ok": True, "data": rows})

    async def _api_hours(request: web.Request) -> web.Response:
        rows = await storage.hour_analytics(days=30)
        tz = cfg.timezone_offset
        for r in rows:
            r["hour_msk"] = (r["hour_utc"] + tz) % 24
        return web.json_response({"ok": True, "data": rows})

    async def _api_posts(request: web.Request) -> web.Response:
        limit = min(int(request.rel_url.query.get("limit", 1000)), 10000)
        rows = await storage.recent_posts(limit=limit)
        result = []
        for r in rows:
            # published_at теперь datetime (TIMESTAMPTZ) — конвертируем в МСК
            dt = r.get("published_at")
            try:
                if isinstance(dt, datetime):
                    from datetime import timedelta

                    tz = cfg.timezone_offset
                    dt_msk = dt + timedelta(hours=tz)
                    ts_msk = dt_msk.strftime("%d.%m.%Y %H:%M") + f" {cfg.timezone_name}"
                else:
                    ts_msk = str(dt) if dt else "--"
            except Exception:
                ts_msk = str(dt) if dt else "--"
            result.append(
                {
                    "topic": r.get("topic", ""),
                    "text": r.get("text", ""),
                    "format": r.get("format", ""),
                    "provider": r.get("provider", ""),
                    "provider_label": ai_label(r.get("provider", "")),
                    "tokens_used": r.get("tokens_used", 0),
                    "created_at_msk": ts_msk,
                }
            )
        return web.json_response({"ok": True, "data": result})

    app.router.add_get("/", _index)
    app.router.add_get("/api/stats", _api_stats)
    app.router.add_get("/api/formats", _api_formats)
    app.router.add_get("/api/hours", _api_hours)
    app.router.add_get("/api/posts", _api_posts)
