"""Login with Auth0 on (as on the live server): admins use their local password, customers use Auth0."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import auth as auth_api
from app.core.errors import AppError
from tests.test_moderation import PASSWORD, make_user


@pytest.fixture(autouse=True)
def no_login_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests log in many times; the per-IP limit (real Redis) is tested elsewhere."""

    async def allow(request: object) -> None:
        return None

    monkeypatch.setattr(auth_api, "_enforce_login_rate_limit", allow)


@pytest.fixture
def auth0(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Auth0 switched on; it accepts only the passwords listed in `state["accepts"]`."""
    state: dict[str, Any] = {"calls": [], "accepts": set()}

    async def fake_auth0_login(*, email: str, password: str) -> dict[str, Any]:
        state["calls"].append(email)
        if password not in state["accepts"]:
            raise AppError("invalid_credentials", "Invalid email or password", status_code=401)
        return {"access_token": "x"}

    monkeypatch.setattr(auth_api, "is_auth0_configured", lambda: True)
    monkeypatch.setattr(auth_api, "auth0_password_login", fake_auth0_login)
    return state


async def login(client: AsyncClient, email: str, password: str) -> int:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return resp.status_code


@pytest.mark.parametrize("role", ["super_admin", "platform_admin"])
async def test_admin_logs_in_with_local_password_without_auth0(
    client: AsyncClient, session: AsyncSession, auth0: dict[str, Any], role: str
) -> None:
    admin = await make_user(session, role)
    assert await login(client, admin.email.upper(), PASSWORD) == 200
    assert auth0["calls"] == []  # Auth0 never saw the admin's password


async def test_admin_wrong_password_is_refused(
    client: AsyncClient, session: AsyncSession, auth0: dict[str, Any]
) -> None:
    admin = await make_user(session, "super_admin")
    assert await login(client, admin.email, "not-the-password") == 401
    assert auth0["calls"] == [admin.email]  # Auth0 got the final say and refused


async def test_admin_known_only_to_auth0_still_works(
    client: AsyncClient, session: AsyncSession, auth0: dict[str, Any]
) -> None:
    admin = await make_user(session, "super_admin")
    auth0["accepts"].add("auth0-only-password")
    assert await login(client, admin.email, "auth0-only-password") == 200


async def test_customers_still_need_auth0(
    client: AsyncClient, session: AsyncSession, auth0: dict[str, Any]
) -> None:
    owner = await make_user(session, "owner")
    # The local hash is not enough for a customer while Auth0 is on.
    assert await login(client, owner.email, PASSWORD) == 401
    assert auth0["calls"] == [owner.email]


async def test_disabled_admin_cannot_log_in(
    client: AsyncClient, session: AsyncSession, auth0: dict[str, Any]
) -> None:
    admin = await make_user(session, "platform_admin")
    admin.banned_at = admin.created_at
    await session.commit()
    assert await login(client, admin.email, PASSWORD) == 403
