"""WhatsApp QR linking (GET /channels/whatsapp/qr + the WAHA adapter).

The QR must show up even when two polls race, when the session has FAILED (expired QR codes), or while
the next code is being drawn, and gateway errors must come back as a clear message instead of a blank or
misleading one. WAHA is faked with respx; nothing leaves the machine.
"""

import uuid

import httpx
import jwt
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.channels.waha import WhatsAppQRAdapter
from app.config import settings as app_settings
from app.models.tenants import Tenant

WAHA = "http://waha.test"
NAME = "tenant_abc"
SESSION_URL = f"{WAHA}/api/sessions/{NAME}"
PNG = b"\x89PNG\r\n\x1a\nfake"


@pytest.fixture(autouse=True)
def _fresh_config_cooldown() -> None:
    from app.adapters.channels import waha as waha_module

    waha_module._config_updated_at.clear()


def adapter() -> WhatsAppQRAdapter:
    return WhatsAppQRAdapter(session_name=NAME, base_url=WAHA, api_key="")


@respx.mock
async def test_concurrent_create_conflict_reads_the_session_instead_of_failing() -> None:
    # Two polls both saw 404; the other one created the session first, so ours gets 422 "already exists".
    get = respx.get(SESSION_URL).mock(
        side_effect=[httpx.Response(404), httpx.Response(200, json={"name": NAME, "status": "STARTING"})]
    )
    respx.post(f"{WAHA}/api/sessions").mock(
        return_value=httpx.Response(422, json={"message": f"Session '{NAME}' already exists"})
    )

    state = await adapter().get_session_state()

    assert state["status"] == "STARTING"
    assert get.call_count == 2


@respx.mock
async def test_missing_session_is_created() -> None:
    respx.get(SESSION_URL).mock(return_value=httpx.Response(404))
    create = respx.post(f"{WAHA}/api/sessions").mock(
        return_value=httpx.Response(201, json={"name": NAME, "status": "STARTING"})
    )

    state = await adapter().get_session_state()

    assert state["status"] == "STARTING"
    assert create.called


@respx.mock
async def test_failed_session_is_restarted_so_a_new_qr_comes() -> None:
    respx.get(SESSION_URL).mock(return_value=httpx.Response(200, json={"name": NAME, "status": "FAILED"}))
    restart = respx.post(f"{SESSION_URL}/restart").mock(return_value=httpx.Response(201, json={}))

    state = await adapter().get_session_state()

    assert restart.called
    assert state["status"] == "STARTING"


@respx.mock
async def test_failed_session_without_restart_endpoint_is_stopped_and_started() -> None:
    respx.get(SESSION_URL).mock(return_value=httpx.Response(200, json={"name": NAME, "status": "FAILED"}))
    respx.post(f"{SESSION_URL}/restart").mock(return_value=httpx.Response(404))
    stop = respx.post(f"{SESSION_URL}/stop").mock(return_value=httpx.Response(201, json={}))
    start = respx.post(f"{SESSION_URL}/start").mock(return_value=httpx.Response(201, json={}))

    state = await adapter().get_session_state()

    assert stop.called and start.called
    assert state["status"] == "STARTING"


@respx.mock
async def test_stopped_session_already_started_by_another_poll_is_fine() -> None:
    respx.get(SESSION_URL).mock(return_value=httpx.Response(200, json={"name": NAME, "status": "STOPPED"}))
    respx.post(f"{SESSION_URL}/start").mock(
        return_value=httpx.Response(422, json={"message": "already started"})
    )

    state = await adapter().get_session_state()

    assert state["status"] == "STARTING"


@respx.mock
async def test_qr_not_ready_yet_returns_no_image_without_error() -> None:
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(200, json={"name": NAME, "status": "SCAN_QR_CODE"})
    )
    respx.get(f"{WAHA}/api/{NAME}/auth/qr").mock(
        return_value=httpx.Response(422, json={"message": "not ready"})
    )

    state = await adapter().get_session_state()

    assert state == {"status": "SCAN_QR_CODE", "me": None, "qr_data_url": None}


@respx.mock
async def test_qr_image_becomes_a_data_url() -> None:
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(200, json={"name": NAME, "status": "SCAN_QR_CODE"})
    )
    respx.get(f"{WAHA}/api/{NAME}/auth/qr").mock(
        return_value=httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
    )

    state = await adapter().get_session_state()

    assert str(state["qr_data_url"]).startswith("data:image/png;base64,")


# --- the route ------------------------------------------------------------


def auth(tenant_id: uuid.UUID, role: str = "owner") -> dict[str, str]:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "tid": str(tenant_id), "role": role}, app_settings.JWT_SECRET, "HS256"
    )
    return {"Cookie": f"access_token={token}"}


@pytest.fixture
async def tenant(session: AsyncSession) -> Tenant:
    row = Tenant(name="QR tenant")
    session.add(row)
    await session.flush()
    return row


@pytest.fixture
def waha(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(app_settings, "WAHA_BASE_URL", WAHA)
    monkeypatch.setattr(app_settings, "WAHA_API_KEY", "")
    return WAHA


def tenant_session_url(tenant: Tenant) -> str:
    return f"{WAHA}/api/sessions/tenant_{tenant.id.hex}"


@respx.mock
async def test_route_returns_the_qr_after_a_create_race(
    client: AsyncClient, tenant: Tenant, waha: str
) -> None:
    name = f"tenant_{tenant.id.hex}"
    respx.get(tenant_session_url(tenant)).mock(
        side_effect=[
            httpx.Response(404),
            httpx.Response(200, json={"name": name, "status": "SCAN_QR_CODE"}),
        ]
    )
    respx.post(f"{WAHA}/api/sessions").mock(
        return_value=httpx.Response(422, json={"message": "already exists"})
    )
    respx.get(f"{WAHA}/api/{name}/auth/qr").mock(
        return_value=httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
    )

    resp = await client.get("/api/v1/channels/whatsapp/qr", headers=auth(tenant.id))

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "SCAN_QR_CODE"
    assert body["waha_available"] is True
    assert body["qr_data_url"].startswith("data:image/png;base64,")


@respx.mock
async def test_route_timeout_gives_a_clear_message(client: AsyncClient, tenant: Tenant, waha: str) -> None:
    respx.get(tenant_session_url(tenant)).mock(side_effect=httpx.ReadTimeout("timed out"))

    resp = await client.get("/api/v1/channels/whatsapp/qr", headers=auth(tenant.id))

    body = resp.json()
    assert body["status"] == "UNAVAILABLE"
    assert body["waha_available"] is False
    assert "did not respond" in body["error"] and "ReadTimeout" in body["error"]


@respx.mock
async def test_route_gateway_error_names_the_status_without_internal_urls(
    client: AsyncClient, tenant: Tenant, waha: str
) -> None:
    respx.get(tenant_session_url(tenant)).mock(return_value=httpx.Response(500, text="boom"))

    resp = await client.get("/api/v1/channels/whatsapp/qr", headers=auth(tenant.id))

    body = resp.json()
    assert body["status"] == "UNAVAILABLE"
    assert "HTTP 500" in body["error"]
    assert WAHA not in body["error"]


@respx.mock
async def test_route_uses_only_the_callers_tenant_session(
    client: AsyncClient, session: AsyncSession, waha: str
) -> None:
    a, b = Tenant(name="A"), Tenant(name="B")
    session.add_all([a, b])
    await session.flush()
    route_a = respx.get(tenant_session_url(a)).mock(
        return_value=httpx.Response(200, json={"name": "x", "status": "STARTING"})
    )
    route_b = respx.get(tenant_session_url(b)).mock(
        return_value=httpx.Response(200, json={"name": "x", "status": "STARTING"})
    )

    resp = await client.get("/api/v1/channels/whatsapp/qr", headers=auth(a.id))

    assert resp.status_code == 200
    assert route_a.called and not route_b.called


async def test_route_is_owner_only(client: AsyncClient, tenant: Tenant, waha: str) -> None:
    resp = await client.get("/api/v1/channels/whatsapp/qr", headers=auth(tenant.id, role="member"))
    assert resp.status_code == 403


# ------------------------------------------------------------------ incoming messages: the WAHA webhook


def _our_hook() -> dict[str, object]:
    from app.adapters.channels.waha import webhook_config

    return webhook_config()


@respx.mock
async def test_new_session_registers_the_inbound_webhook_with_the_token() -> None:
    from app.core.waha_webhook import TOKEN_HEADER, waha_webhook_token, waha_webhook_url

    respx.get(SESSION_URL).mock(return_value=httpx.Response(404))
    create = respx.post(f"{WAHA}/api/sessions").mock(
        return_value=httpx.Response(201, json={"name": NAME, "status": "STARTING"})
    )

    await adapter().get_session_state()

    import json

    body = json.loads(create.calls.last.request.content)
    hook = body["config"]["webhooks"][0]
    assert hook["url"] == waha_webhook_url()
    assert hook["url"].endswith("/api/v1/webhooks/whatsapp/waha")
    assert hook["events"] == ["message", "call.received"]
    assert {"name": TOKEN_HEADER, "value": waha_webhook_token()} in hook["customHeaders"]


@respx.mock
async def test_relinked_session_without_the_webhook_gets_it() -> None:
    # An old session (made before the webhook existed) waiting for a scan after an unlink.
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(200, json={"name": NAME, "status": "SCAN_QR_CODE", "config": {}})
    )
    update = respx.put(SESSION_URL).mock(return_value=httpx.Response(200, json={}))

    state = await adapter().get_session_state()

    assert update.called
    assert state["status"] == "STARTING"


@respx.mock
async def test_session_that_already_forwards_to_us_is_left_alone() -> None:
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(200, json={"name": NAME, "status": "STARTING", "config": _our_hook()})
    )
    update = respx.put(SESSION_URL).mock(return_value=httpx.Response(200, json={}))

    await adapter().get_session_state()

    assert not update.called


@respx.mock
async def test_a_linked_phone_is_never_restarted_to_add_the_webhook() -> None:
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(200, json={"name": NAME, "status": "WORKING", "config": {}})
    )
    update = respx.put(SESSION_URL).mock(return_value=httpx.Response(200, json={}))

    state = await adapter().get_session_state()

    assert not update.called
    assert state["status"] == "WORKING"


async def test_waha_webhook_rejects_requests_without_the_token(client: AsyncClient) -> None:
    body = {"event": "message", "session": NAME, "payload": {"from": "201000000000@c.us", "body": "hi"}}

    missing = await client.post("/api/v1/webhooks/whatsapp/waha", json=body)
    wrong = await client.post(
        "/api/v1/webhooks/whatsapp/waha", json=body, headers={"X-Nexus-Webhook-Token": "guess"}
    )

    assert missing.status_code == 401
    assert wrong.status_code == 401


async def test_waha_webhook_accepts_the_token(client: AsyncClient) -> None:
    from app.core.waha_webhook import TOKEN_HEADER, waha_webhook_token

    body = {
        "event": "message",
        "session": "tenant_nobody",
        "payload": {"from": "201000000000@c.us", "body": "hi"},
    }
    res = await client.post(
        "/api/v1/webhooks/whatsapp/waha", json=body, headers={TOKEN_HEADER: waha_webhook_token()}
    )

    assert res.status_code == 200
    assert res.json() == {"ok": True, "unknown_session": "tenant_nobody"}


@respx.mock
async def test_webhook_with_hidden_header_values_counts_as_ours() -> None:
    # WAHA may hide header values when it answers; the URL and event are enough, so no restart.
    from app.core.waha_webhook import waha_webhook_url

    hook = {
        "url": waha_webhook_url(),
        "events": ["message"],
        "customHeaders": [{"name": "X", "value": "***"}],
    }
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(
            200, json={"name": NAME, "status": "SCAN_QR_CODE", "config": {"webhooks": [hook]}}
        )
    )
    respx.get(f"{WAHA}/api/{NAME}/auth/qr").mock(return_value=httpx.Response(200, content=PNG))
    update = respx.put(SESSION_URL).mock(return_value=httpx.Response(200, json={}))

    state = await adapter().get_session_state()

    assert not update.called
    assert state["qr_data_url"] is not None


@respx.mock
async def test_config_update_happens_once_not_on_every_poll() -> None:
    # Each update restarts the session (a new QR). Even if WAHA keeps reporting no webhook, the QR being
    # scanned must not be killed every few seconds.
    respx.get(SESSION_URL).mock(
        return_value=httpx.Response(200, json={"name": NAME, "status": "SCAN_QR_CODE", "config": {}})
    )
    respx.get(f"{WAHA}/api/{NAME}/auth/qr").mock(return_value=httpx.Response(200, content=PNG))
    update = respx.put(SESSION_URL).mock(return_value=httpx.Response(200, json={}))

    first = await adapter().get_session_state()
    second = await adapter().get_session_state()
    third = await adapter().get_session_state()

    assert update.call_count == 1
    assert first["status"] == "STARTING"
    assert second["status"] == third["status"] == "SCAN_QR_CODE"


@respx.mock
async def test_unlink_logs_out_and_deletes_the_session() -> None:
    logout = respx.post(f"{SESSION_URL}/logout").mock(return_value=httpx.Response(201, json={}))
    delete = respx.delete(SESSION_URL).mock(return_value=httpx.Response(200, json={}))

    await adapter().logout_session()

    assert logout.called
    assert delete.called
