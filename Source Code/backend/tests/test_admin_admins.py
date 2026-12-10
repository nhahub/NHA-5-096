"""/admin/admins: a Super Admin adds, resets, disables and re-enables normal admins. Nobody else can."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import auth as auth_api
from app.models.moderation import ModerationAction
from app.models.tenants import User
from tests.test_moderation import as_user, make_user


@pytest.fixture(autouse=True)
def no_login_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests log in many times; the per-IP limit (real Redis) is tested elsewhere."""

    async def allow(request: object) -> None:
        return None

    monkeypatch.setattr(auth_api, "_enforce_login_rate_limit", allow)


async def create(client: AsyncClient, super_admin: User, email: str = "New.Admin@Example.com") -> dict:  # type: ignore[type-arg]
    resp = await client.post(
        "/api/v1/admin/admins",
        headers=as_user(super_admin),
        json={"email": email, "full_name": "New Admin"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


async def login(client: AsyncClient, email: str, password: str) -> int:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return resp.status_code


async def test_super_admin_creates_an_admin_who_can_log_in(
    client: AsyncClient, session: AsyncSession
) -> None:
    super_admin = await make_user(session, "super_admin")
    body = await create(client, super_admin)

    admin = body["admin"]
    assert admin["email"] == "new.admin@example.com" and admin["role"] == "platform_admin"
    assert len(body["temporary_password"]) >= 12
    assert await login(client, "new.admin@example.com", body["temporary_password"]) == 200

    listed = (await client.get("/api/v1/admin/admins", headers=as_user(super_admin))).json()["items"]
    assert {a["email"] for a in listed} >= {"new.admin@example.com", super_admin.email}
    assert next(a for a in listed if a["email"] == super_admin.email)["is_you"] is True

    log = await session.scalar(select(ModerationAction).where(ModerationAction.action == "admin_created"))
    assert log is not None and body["temporary_password"] not in log.message


async def test_duplicate_or_customer_email_is_refused(client: AsyncClient, session: AsyncSession) -> None:
    super_admin = await make_user(session, "super_admin")
    owner = await make_user(session, "owner")
    await create(client, super_admin, "dup@example.com")
    for email in ("DUP@example.com", owner.email):
        resp = await client.post(
            "/api/v1/admin/admins", headers=as_user(super_admin), json={"email": email, "full_name": "X Y"}
        )
        assert resp.status_code == 409, resp.text
    owner_after = await session.scalar(
        select(User).where(User.id == owner.id).execution_options(populate_existing=True)
    )
    assert owner_after is not None and owner_after.role == "owner"  # a customer is never turned into an admin


async def test_reset_disable_enable(client: AsyncClient, session: AsyncSession) -> None:
    super_admin = await make_user(session, "super_admin")
    body = await create(client, super_admin, "ops@example.com")
    admin_id, old_password = body["admin"]["id"], body["temporary_password"]
    headers = as_user(super_admin)

    reset = await client.post(f"/api/v1/admin/admins/{admin_id}/reset-password", headers=headers)
    new_password = reset.json()["temporary_password"]
    assert reset.status_code == 200 and new_password != old_password
    assert await login(client, "ops@example.com", old_password) == 401
    assert await login(client, "ops@example.com", new_password) == 200

    disabled = await client.post(
        f"/api/v1/admin/admins/{admin_id}/disable", headers=headers, json={"reason": "left the team"}
    )
    assert disabled.status_code == 200 and disabled.json()["disabled_at"] is not None
    assert await login(client, "ops@example.com", new_password) == 403
    again = await client.post(
        f"/api/v1/admin/admins/{admin_id}/disable", headers=headers, json={"reason": "x y z"}
    )
    assert again.status_code == 409

    enabled = await client.post(f"/api/v1/admin/admins/{admin_id}/enable", headers=headers)
    assert enabled.status_code == 200 and enabled.json()["disabled_at"] is None
    assert await login(client, "ops@example.com", new_password) == 200

    actions = set(await session.scalars(select(ModerationAction.action)))
    assert {"admin_created", "admin_password_reset", "admin_disabled", "admin_enabled"} <= actions


async def test_super_admins_cannot_be_changed_from_the_page(
    client: AsyncClient, session: AsyncSession
) -> None:
    super_admin = await make_user(session, "super_admin")
    other_super = await make_user(session, "super_admin")
    headers = as_user(super_admin)
    for path, body in (
        ("reset-password", None),
        ("disable", {"reason": "not allowed"}),
    ):
        for target in (other_super, super_admin):
            resp = await client.post(f"/api/v1/admin/admins/{target.id}/{path}", headers=headers, json=body)
            assert resp.status_code == 403, resp.text


@pytest.mark.parametrize("role", ["platform_admin", "owner", "member"])
async def test_only_super_admins_manage_admins(client: AsyncClient, session: AsyncSession, role: str) -> None:
    super_admin = await make_user(session, "super_admin")
    target = (await create(client, super_admin, "t@example.com"))["admin"]["id"]
    caller = await make_user(session, role)
    headers = as_user(caller)
    calls = [
        client.get("/api/v1/admin/admins", headers=headers),
        client.post(
            "/api/v1/admin/admins", headers=headers, json={"email": "x@example.com", "full_name": "X Y"}
        ),
        client.post(f"/api/v1/admin/admins/{target}/reset-password", headers=headers),
        client.post(f"/api/v1/admin/admins/{target}/disable", headers=headers, json={"reason": "nope"}),
        client.post(f"/api/v1/admin/admins/{target}/enable", headers=headers),
    ]
    for call in calls:
        assert (await call).status_code == 403
    # A forged role in the token does not help: the role is read from the database.
    forged = as_user(caller, "super_admin")
    assert (await client.get("/api/v1/admin/admins", headers=forged)).status_code == 403


async def test_admins_need_a_login(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/admin/admins")).status_code == 401
