"""Security review fixes (2026-11-07): unsafe production settings, CSV formula injection, alert escaping."""

from typing import Any

import pytest

from app.api.v1.admin.leads import _csv_safe
from app.core.config import Settings

STRONG: dict[str, Any] = {"cookie_secure": True, "secret_key": "s" * 48, "jwt_key": "j" * 48, "encryption_key": "e" * 44, "ip_hash_salt": "i" * 48}


@pytest.mark.parametrize("env", ["staging", "production"])
def test_production_refuses_dev_default_secrets(env: str) -> None:
    with pytest.raises(ValueError, match="JWT_KEY"):
        Settings(env=env, cookie_secure=True, _env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize("field", ["secret_key", "jwt_key", "encryption_key", "ip_hash_salt"])
def test_production_refuses_short_or_empty_secret(field: str) -> None:
    with pytest.raises(ValueError, match=field.upper()):
        Settings(env="production", _env_file=None, **{**STRONG, field: ""})  # type: ignore[arg-type]


def test_production_requires_secure_cookies() -> None:
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(env="production", _env_file=None, **{**STRONG, "cookie_secure": False})  # type: ignore[arg-type]


def test_production_accepts_strong_settings() -> None:
    s = Settings(env="production", _env_file=None, **STRONG)  # type: ignore[arg-type]
    assert s.cors_origins == []  # admin API is same-origin; no cross-origin credentials by default


def test_local_env_keeps_dev_defaults() -> None:
    assert Settings(env="local", _env_file=None).jwt_key.get_secret_value()  # type: ignore[call-arg]


@pytest.mark.parametrize("value", ["=HYPERLINK(\"http://x\")", "+998901234567", "-1", "@SUM(A1)", "\tcmd", "\r=1"])
def test_csv_cells_neutralized(value: str) -> None:
    assert _csv_safe(value) == "'" + value


@pytest.mark.parametrize("value", ["Ali", "ali@example.com", 42, "", None])
def test_csv_plain_cells_untouched(value: Any) -> None:
    assert _csv_safe(value) == value


async def test_alert_text_is_html_escaped(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import notify
    from app.workers.main import send_alert

    sent: list[str] = []

    async def fake_send(text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(notify, "send_telegram", fake_send)
    await send_alert({}, 'Taklif (<a href="https://evil.example">bosing</a>)')
    assert sent == ['Taklif (&lt;a href="https://evil.example"&gt;bosing&lt;/a&gt;)']


async def test_planted_csrf_cookie_is_rejected(client: Any, owner: Any) -> None:
    """A sibling subdomain can plant jx_csrf=<anything>; the header must still match the session-bound token."""
    from tests.conftest import csrf

    real = csrf(client)
    client.cookies.set("jx_csrf", "attacker-chosen")
    body = {"slug": "csrf-test", "title": "CSRF"}
    r = await client.post("/api/v1/admin/categories", json=body, headers={"X-CSRF-Token": "attacker-chosen"})
    assert r.status_code == 403 and r.json()["type"] == "csrf_failed"
    assert (await client.post("/api/v1/admin/categories", json=body, headers=real)).status_code == 201


async def test_public_cache_ignores_junk_query_params(client: Any) -> None:
    from app.core.redis import get_redis

    for i in range(5):
        assert (await client.get(f"/api/v1/projects?junk={i}&page=1")).status_code == 200
    assert (await client.get("/api/v1/posts?q=salom")).status_code == 200
    keys = [k async for k in get_redis().scan_iter("pub:*")]
    assert len(keys) == 1, keys  # one key for projects page 1; junk params and free-text search add nothing


async def test_openapi_hidden_on_staging(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings
    from app.main import create_app

    monkeypatch.setattr(get_settings(), "env", "staging")
    app = create_app()
    assert app.openapi_url is None and app.docs_url is None


# ---- 2026-12-13 hardening pass ----------------------------------------------------------------


@pytest.mark.parametrize("to_path", ["//evil.example/x", "/\\evil.example", "/ok\\..\\x", "\\\\evil.example"])
async def test_redirect_refuses_protocol_relative_targets(client: Any, owner: Any, to_path: str) -> None:
    from tests.conftest import csrf

    r = await client.post("/api/v1/admin/redirects", json={"from_path": "/eski/", "to_path": to_path},
                          headers=csrf(client))
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("to_path", ["/yangi/", "https://t.me/jamolxon"])
async def test_redirect_accepts_internal_and_explicit_https(client: Any, owner: Any, to_path: str) -> None:
    from tests.conftest import csrf

    r = await client.post("/api/v1/admin/redirects", json={"from_path": "/eski/", "to_path": to_path},
                          headers=csrf(client))
    assert r.status_code == 201, r.text


async def test_resolve_ignores_legacy_protocol_relative_rows(client: Any) -> None:
    from app.core.db import get_sessionmaker
    from app.models import Redirect

    async with get_sessionmaker()() as s:
        s.add(Redirect(from_path="/eski/", to_path="//evil.example", code=301))
        await s.commit()
    r = await client.get("/api/v1/resolve", params={"path": "/eski/"})
    assert r.status_code == 404


async def test_rate_limit_counter_always_has_ttl() -> None:
    from app.core.ratelimit import hit
    from app.core.redis import get_redis

    allowed, retry = await hit("ttl-test", 2, 60)
    assert allowed and 0 < retry <= 60
    await hit("ttl-test", 2, 60)
    allowed, _ = await hit("ttl-test", 2, 60)
    assert not allowed
    assert 0 < await get_redis().ttl("rl:ttl-test") <= 60  # never -1 (a counter without TTL locks forever)
    # A later hit must not extend the window (fixed window, EXPIRE NX).
    await get_redis().expire("rl:ttl-test", 5)
    await hit("ttl-test", 2, 60)
    assert await get_redis().ttl("rl:ttl-test") <= 5


@pytest.mark.parametrize("body", ["[]", "\"x\"", "not json", "{\"callback_query\": \"x\"}",
                                  "{\"callback_query\": {\"message\": \"x\", \"data\": \"lead:1:spam\"}}"])
async def test_telegram_webhook_tolerates_malformed_updates(client: Any, monkeypatch: pytest.MonkeyPatch,
                                                            body: str) -> None:
    from pydantic import SecretStr

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "telegram_webhook_secret", SecretStr("hook-secret"))
    monkeypatch.setattr(get_settings(), "telegram_chat_id", "42")
    r = await client.post("/api/v1/telegram/webhook", content=body,
                          headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret", "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json() == {"ok": True}


async def test_telegram_webhook_requires_configured_chat(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """With TELEGRAM_CHAT_ID unset, an update without a chat must not match the empty value."""
    from unittest.mock import AsyncMock, patch

    from pydantic import SecretStr

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "telegram_webhook_secret", SecretStr("hook-secret"))
    monkeypatch.setattr(get_settings(), "telegram_chat_id", "")
    update = {"callback_query": {"id": "1", "data": "lead:00000000-0000-0000-0000-000000000000:spam"}}
    with patch("app.api.v1.public.routes.telegram_call", AsyncMock()) as tg:
        r = await client.post("/api/v1/telegram/webhook", json=update,
                              headers={"X-Telegram-Bot-Api-Secret-Token": "hook-secret"})
    assert r.status_code == 200 and not tg.called
