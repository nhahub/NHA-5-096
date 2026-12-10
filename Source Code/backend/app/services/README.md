# Service modules

## Knowledge

`app.services.knowledge` provides tenant-scoped company knowledge retrieval:

- `get_knowledge_text(session, tenant_id, max_chars=120_000)` concatenates ready files in created-at
  order without cutting complete file blocks.
- `search_knowledge(session, tenant_id, query, k=5)` returns ranked keyword matches prefixed by filename.
- `extract_knowledge_text(...)` extracts and normalizes PDF, DOCX, Markdown and text files.

The API stores files under `UPLOAD_DIR/<tenant_id>/` and never exposes raw extraction exceptions or
filesystem paths. Upload/database failures are logged server-side and returned as safe contract error codes.

## Reports (P4-3)

`app.services.reports`: tenant-scoped SQL aggregates for `/reports/*` (summary with the previous equal-length period,
funnel, segments, costs, timeseries). Ranges are Cairo calendar days, both inclusive (default: the last 30 days).
Every metric's definition is in the module docstring and in `METRIC_DEFINITIONS` (sent with each KPI so the UI can
show it as a tooltip). AI cost is an estimate at the paid list price (`cost_is_estimated: true`).

## CRM (P4-1)

`app.services.crm`: lead detail, status/pause changes (through `lead_state.transition`, actor `user`), notes,
won/lost outcomes (pauses the agent, then `insights.on_outcome_recorded` after the commit), manual contacts
(phones normalized to E.164; a mobile unblocks a `no_contact` lead), manual WhatsApp text (409 `window_closed`
outside the 24h window) and the Excel export. Opted-out leads cannot be moved or messaged from here.

### Automatic start after setup (`setup_kickoff.py`)

- When PUT `/settings` moves `onboarding_completed` from false to true, `kickoff_after_onboarding` queues the first
  ICP build (`job_build_icp`, `then_source=True`, trigger `chained`). When the ICP succeeds, the job queues the first
  sourcing run (trigger `chained`) with the tenant's `daily_new_leads_target`. The owner presses no more buttons.
- The first run uses the same live sources as "Run Live Search", except in development with
  `USE_MOCK_ADAPTERS=true`, where it uses the registry's mock search (`first_run_mode()`), so a local setup shows
  leads without touching real businesses.
- A queue failure never fails the settings save; the "Generate ICP" and "Run Live Search" buttons still work and are
  the way to re-run after changing the settings (changing settings does not re-run anything by itself).
- `queue_icp_build` / `queue_sourcing` are also what POST `/icp/generate` and POST `/runs/sourcing` use, so the
  checks (onboarding done, active ICP, one sourcing run at a time) live in one place.
- DELETE `/channels/whatsapp` also logs a QR-linked number out of the WAHA gateway, so "Change number" can scan a
  new phone.

### Automatic first messages (no daily quota)

- Every lead with a mobile gets its first message written by the AI as soon as it is ready, and the message waits
  for the owner's approval (Outreach page). Ready means `enriched`: a found lead after scoring + enrichment, a
  `no_contact` lead once find-phones finds a number, or a lead added by hand (POST `/leads` queues
  `job_outreach_lead_added`, which moves it `new → qualified → enriched` without scoring).
- `job_enrich_leads` and `job_find_missing_phones` call `outreach.request_drafts` (→ `job_outreach_tenant`), so
  messages appear right away; the 5-minute `job_outreach_tick` catches anything missed. A pass takes
  `TICK_BATCH` (25) leads and the next pass takes the rest.
- There is no daily quota and no time window for writing: `daily_send_cap` is no longer enforced (the column and the
  API field stay for compatibility). Sending still happens only inside quiet hours on working days, never to an
  opted-out lead, and through demo routing.
- With the agent switched off, messages are still written but every one waits for approval, whatever the autonomy
  mode. A suspended workspace gets nothing.

### Manual WhatsApp messages from the lead page

- `crm.send_manual_message` (POST `/leads/{id}/messages`). Inside the 24h customer-service window (the lead wrote
  in the last 24h) the text goes out through the Cloud API as before (kind `text`, queued).
- Outside the window WhatsApp only allows approved templates, so the message is stored as **assisted** (kind
  `assisted`, status `awaiting_manual_send`, purpose `reply`) and the response carries a `wa_link`. The owner sends it
  from their own WhatsApp, then clicks "I sent it" (POST `/outreach/messages/{id}/mark-sent`). The message also shows
  in Outreach → Assisted.
- The link comes from `messaging.wa_link_for`: it opens the lead's real number. Demo mode is off by default
  (migration 0025); only a workspace that switches it on (the seed-demo tenant) gets links that open the lead's whitelisted test phone, never the real
  number. 409 `demo_whitelist_empty` / `no_mobile` when no link can be built; nothing is stored then. Opted-out leads
  are refused (409 `opted_out`).
- GET `/leads/{id}` returns `wa_link` on messages still waiting to be sent.
- A **QR-linked** WhatsApp (`messaging.is_qr_linked`) has no 24h window, so manual messages always go out directly
  (kind `text`, queued). GET `/leads/{id}` returns `can_send_direct` (window open or QR-linked) so the page shows
  "Send" instead of "Open in my WhatsApp".
- **Write with AI** (`outreach.draft_lead_message`, POST `/outreach/leads/{id}/draft`): the message personalizer
  writes the next message for one lead (first touch, or a follow-up when we already wrote to them) and returns
  `{text, rationale, purpose, run_id}`. Nothing is saved or sent, the status does not move and the daily cap is not
  used, so it works for any lead, including a hand-added `new` one. Traced as an `outreach_tick` run. Opted-out →
  400, no active ICP → 400 `no_active_icp`, model failure → 502 `ai_error`. The text lands in the message box; the
  owner edits it and sends it like any manual message.

### Adding and deleting leads by hand

- `crm.create_lead` (POST `/leads`): a lead with source `manual` and status `new`. The phone is required and must
  be an Egyptian mobile (outreach is WhatsApp-only; a landline is 422 `not_a_mobile`); it becomes the primary mobile
  contact and the dedupe key (`mobile:+20…`), so a mobile already on another lead is 409 `duplicate_lead`. A manual lead is not
  scored automatically (scoring runs per sourcing run); move it along the pipeline from the lead page.
- `crm.delete_lead` (DELETE `/leads/{id}`): a **soft delete**. `leads.deleted_at` is set, the agent is paused,
  `next_action_at` is cleared and drafts still waiting on the owner (`pending_approval`, `awaiting_manual_send`) are
  rejected. The row, history, opt-out and dedupe key stay, so sourcing never re-adds the business and an opted-out
  lead can never be messaged again. Every list, count, detail, export, dashboard figure and agent job filters
  `deleted_at IS NULL`; a deleted lead is 404 everywhere. There is no undelete yet.

### Which scraped contacts are kept (`contact_filter.py`)

`enrichment.collect_contacts` passes every contact (new and already saved) through
`contact_filter.select_contacts` before saving, so a lead keeps only what someone would use to reach the business:

- every phone number (mobiles and landlines, E.164);
- one WhatsApp link, rewritten to `https://wa.me/<number>` (it marks which mobile is on WhatsApp);
- up to two emails, without placeholder (`example.com`), tracking (`sentry`, `wixpress`) or no-reply addresses;
- one Facebook page, one Instagram account and one website, in one canonical form. Share links, posts, help and
  brand pages (`facebook.com/brand/…`) and the platforms' own accounts (`instagram.com/whatsapp`) are dropped; a
  named Facebook page beats a numeric `profile.php?id=` one.

Contacts the owner added (`manual`) or a lead sent (`lead_initiated`) are always kept. Saved junk is removed the
next time the lead is enriched, and migration 0026 cleaned every lead once.

### Finding missing phone numbers (`phone_finder.py`)

Leads without a mobile cannot get a WhatsApp message, so the agent looks for the number by itself; there is no
button. `find_missing_phones` takes every non-deleted, non-opted-out lead of the tenant without a mobile contact
(not searched in the last 7 days) and runs, through `enrichment.collect_contacts`:

1. the phone Google already returned (stored in `lead.raw`),
2. the business website and its contact pages,
3. a Google web search for the number (`web_phone_search`, with the Serper / CSE key from Super Admin → Search
   sources): one query for the business's number, then one over its Facebook and Instagram pages. Numbers are read
   from Google's results and kept only when the same result names the business. Facebook and Instagram themselves
   are never opened (their terms forbid scraping and they need a login),
4. in the daily run, a Place Details lookup with the lead's Google place id (official Places API).

It runs after every sourcing run for the new leads and every day (with the 09:00 cycle) for older leads. Found
numbers become contacts; a `no_contact` lead that gets a mobile moves to `enriched` and the outreach tick picks it
up. `lead.raw.phone_search` records the last search (`at`, `found`). Without a search key step 3 is skipped and the
run's `find_phones.sources` step says so.

### Numbers that are not on WhatsApp (`contacts.on_whatsapp`)

When WhatsApp answers error 131026 (undeliverable: not on WhatsApp, or the number blocked the business) the mobile
is marked `on_whatsapp = false`; a delivered message marks it `true`. Sending skips numbers marked false and tries
the lead's next mobile; with none left the message fails with `not_on_whatsapp` and the lead page tells the owner to
call or add another number. Demo-routed messages (sent to the test phone) never change this flag.

## Moderation (`abuse.py`, `api/admin_moderation.py`)

Catches customers who try to misuse the AI agent and lets the NEXUS team act on it. The customer never sees it.

- **Detection** (`abuse.detect` / `abuse.record`): runs on text the logged-in customer types, never on messages
  from real leads. Places: `POST /leads` (all business fields) and the "Simulate Inbound Reply" box. Categories:
  `prompt_injection` and `deception` (high), `price_manipulation` and `malicious_link` (low; two of them make
  medium). Nothing is blocked here: the agents already have their own guards. A flag keeps a copy of the text and
  the lead name, so it stays after the customer deletes the lead.
- **Leads who manipulate the AI** (`workers/jobs/inbound.py`): a real WhatsApp message from a lead is checked
  with `abuse.detect` (injection / deception only) before any LLM call. On a match the AI does not reply, it is
  paused for that lead only (`agent_paused`), and the owner gets a `wants_management` notification. No abuse flag
  is recorded: the lead did it, not our customer. Tests: `tests/test_lead_manipulation.py`.
- **Admin page** `/admin/moderation` (frontend `features/admin/components/moderation-*.tsx`): flags by status and
  severity, the exact text with the matched words, the customer, their other flags, and the history.
- **Actions**: a warning is an in-app `admin_message` notification (red in the customer's bell). A ban blocks
  login and every API call (403 `account_banned`). A suspended workspace blocks all its users (403
  `workspace_suspended`), turns `agent_enabled` off, and the inbound job skips it.
- **Roles**: `platform_admin` reviews, dismisses, warns and bans. `super_admin` also lifts bans, suspends or
  restores a whole workspace and reads the audit log (`GET /admin/moderation/actions`). Admins cannot ban each
  other and the "NEXUS Platform" workspace cannot be suspended. Roles are read from the database
  (`core/security.require_admin` / `require_super_admin`).
- **Admin logins** (`app/cli/create_admin.py`, ships in the API image): `uv run poe create-admin --email E --role
  platform_admin|super_admin [--write-to FILE | --ask-password]`. On the server: `docker compose -f
  docker-compose.prod.yml run --rm --no-deps api python -m app.cli.create_admin --email E --role super_admin
  --ask-password` (hidden prompt, at least 12 characters).
- **Admins page** `/admin/admins` (Super Admin only, `api/admin_admins.py`, `services/admins.py`): add a normal
  admin (a temporary password is shown once), reset a password, disable or re-enable. Super Admins are not
  managed there, only on the server with `create_admin --role super_admin --ask-password`. Tests:
  `tests/test_admin_admins.py`.
- **Dashboard and Customers** (`api/admin_customers.py`, both admin roles, read-only): `/admin/overview`
  (platform numbers, 14-day activity, newest workspaces, a "needs attention" list) and `/admin/customers`
  (search, status filter, per-workspace usage and detail). Actions reuse `/admin/moderation`. Tests:
  `tests/test_admin_customers.py`.
- **Admin login with Auth0 on**: admins are created here, not in Auth0, so `POST /auth/login` checks an
  admin's local password first; if it does not match, Auth0 decides as before. Customers always go through Auth0
  when it is configured. Tests: `tests/test_admin_login.py`.
- **Older data**: `uv run poe scan-abuse` reports, `--apply` flags; the user is guessed as the workspace owner.
- Tests: `tests/test_moderation.py`.

## Support tickets (`support.py`, `api/support.py`, `api/admin_support.py`)
- **Customers** (`/support`): any user of a workspace opens a ticket (subject, topic, description), reads the
  replies, answers, and closes it. A ticket belongs to the workspace, so teammates see it too. At most 10
  unresolved tickets per workspace (409 `too_many_open_tickets`). Admins get a 403 here.
- **NEXUS team** (`/admin/support`, `platform_admin` and `super_admin`): an inbox across every workspace with
  "need a reply" (the customer wrote last), urgent and "assigned to me" counts, status/priority filters and search
  by subject, #number, workspace or email. A reply sends a `support_reply` notification to the workspace bell and
  sets the status (default `waiting_customer`); the customer sees "NEXUS Support", not the admin's name.
- **Status flow**: open → (admin replies) waiting_customer → (customer replies) open; an admin who takes an open
  ticket moves it to in_progress; resolved/closed set `closed_at`, and a customer reply reopens the ticket.
- Bodies are plain text from people: stored and shown as text (`dir="auto"`), never sent to an LLM.
