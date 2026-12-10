# How adapters work in this repository

Business code depends on the Protocols and Pydantic models in `app/adapters/base.py`. It must obtain
concrete implementations only through `app/adapters/registry.py`; business code must not import a
concrete search, enrichment, channel or notification adapter directly.

## Mock versus real mode

Set `USE_MOCK_ADAPTERS=true` for deterministic local development and tests. The registry returns the
mock implementations and never makes external network calls.

Set `USE_MOCK_ADAPTERS=false` only with the real provider credentials. Real modules are imported lazily,
so unrelated unavailable providers do not break application startup.

The server always runs the real adapters: `docker-compose.prod.yml` sets `USE_MOCK_ADAPTERS: "false"` for the
API and the worker, whatever `.env` says (a test checks it). In mock mode the search invents "Demo …" businesses
and the enricher invents phone numbers, which must never reach production. Messages stay safe through each
company's demo mode.

## Adapter interfaces

- Search: `SearchSource.search(...)`
- Enrichment: `Enricher.enrich(...)`. Enrichers: `places_contacts` (the phone Google already returned),
  `website_crawler` (the business website and its contact pages, robots.txt respected), `places_details`
  (find-phones: the official Places API Place Details lookup, only when the caller passes `place_id` and no phone
  is known; built by `registry.get_place_details` with the Google Places key saved in Super Admin → Search
  sources, else `GOOGLE_PLACES_API_KEY`) and `web_phone_search` (find-phones: Google results through Serper /
  CSE, built by `registry.get_phone_web_search` with the Super Admin's key, never in mock mode). Google Maps,
  Facebook and Instagram pages are never scraped. A lead found by the agent that still has no mobile after
  find-phones tried every source is dropped (hidden, dedupe key kept so it is never found again); a lead whose
  search hit an error is kept and retried after a week; a lead added by hand is never dropped.
- Channels: `ChannelAdapter.send_template(...)`, `send_text(...)`, `check_connection(...)`, and
  `list_templates(...)`
- Notifications: `Notifier.notify(...)`

## Adding a provider

1. Add a module next to the existing provider modules.
2. Implement the matching Protocol from `app/adapters/base.py`.
3. Register the module and class in `app/adapters/registry.py`.
4. Add provider-specific unit tests that use mock HTTP responses.
5. Document its environment variables without adding secret values.

Missing real adapters must raise a clear `NotImplementedError` naming the task that owns the provider.

## WhatsApp QR linking (WAHA)
`channels/waha.py` (`WhatsAppQRAdapter`) links a customer's own WhatsApp number through a WAHA gateway, one session
per tenant (`tenant_<uuid hex>`). `GET /api/v1/channels/whatsapp/qr` calls `get_session_state()` on every poll
(the UI polls every 3 seconds), which:
- creates the session if WAHA does not know it, and reads it again when a concurrent poll created it first
  (WAHA answers 409/422);
- starts a `STOPPED` session and restarts a `FAILED` one (WAHA fails a session when nobody scans before its QR codes
  run out), falling back to stop + start when `/restart` is missing;
- returns `qr_data_url: null` while the next QR code is not ready yet; the caller just polls again.
Network errors raise `httpx.TransportError` and other gateway errors `httpx.HTTPStatusError`; the route turns both
into `status: "UNAVAILABLE"` with a short message, and the UI shows it with a Try again button.
### Incoming messages (replies)
WAHA forwards a message to the app only when the session has a webhook. Every session is created with
`config.webhooks` = `{url, events: ["message"], customHeaders: [X-Nexus-Webhook-Token]}`
(`app/core/waha_webhook.py`):
- URL: `WAHA_WEBHOOK_URL`, else `PUBLIC_BASE_URL` + `/api/v1/webhooks/whatsapp/waha`. WAHA runs on the server
  host, so this URL must be reachable from there.
- Token: `WAHA_WEBHOOK_SECRET`, else derived from `JWT_SECRET`. `POST /api/v1/webhooks/whatsapp/waha` answers 401
  without it, so nobody else can post fake replies.
- An existing session without the webhook gets it through a config update while it is not `WORKING`, at most
  once per 10 minutes per session: an update restarts the session, and repeating it on every QR poll killed the
  QR being scanned (the phone said "check your connection"). Only the URL and event are compared, since WAHA may
  hide header values. A linked phone is never restarted for it.
- Unlink logs the phone out **and deletes the session**, so the next link creates a fresh one with the webhook.
- In production (`docker-compose.prod.yml`) the URL is `http://127.0.0.1:8000/...`: WAHA runs on the host network
  and the API is published there; the server may not reach its own public https address from the inside.

Tests: `tests/test_whatsapp_qr.py` (WAHA faked with respx).
