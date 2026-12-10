# CONTRACTS — source of truth

> Every task builds against this file. To change it: announce the change in the group chat first, then push it as its own commit whose message starts with `contract:`.
> Names here (tables, columns, enums, functions, routes) must be used **exactly**.

## 1. Conventions
- All tables: `id UUID PK default gen_random_uuid()`, `created_at timestamptz default now()`, `updated_at timestamptz` (auto-updated).
- Tenant-scoped tables have `tenant_id UUID NOT NULL FK tenants(id)` + an index on it.
- Enums are stored as Postgres `text` with a CHECK constraint (easier migrations) and mirrored as Python `StrEnum` in `app/models/enums.py` and TS union types in `frontend/src/lib/types.ts`.
- Phone numbers are stored in **E.164** (`+201012345678`).
- Money: `numeric(12,6)` USD for LLM cost; `numeric(14,2)` EGP for deal value.
- Times: UTC in the DB; business rules (quiet hours, cron) use `Africa/Cairo`.
- API: JSON, under `/api/v1`. Errors: `{"error": {"code": "snake_case", "message": "..."}}`. Lists: `?page=1&page_size=25` → `{"items": [...], "total": n}`.
- Errors are raised as `AppError(code, message, status_code)` from `app/core/errors.py` (scaffold); the global handler renders the shape above. Unknown routes, validation errors and crashes use the same shape (`not_found`, `validation_error`, `internal_error`).
- Routers: any `app/api/<area>.py` exposing `router` is auto-mounted under `/api/v1`. Jobs: any `async def job_*` in `app/workers/jobs/*.py` is auto-registered; cron jobs go in a module-level `CRON_JOBS` list.
- Auth: JWT in an httpOnly cookie `access_token`. The FastAPI dependency `get_current_user` returns `CurrentUser(user_id, tenant_id, role)`; it answers 403 `account_banned` for a banned user and 403 `workspace_suspended` for a suspended tenant (login too). Platform-admin routes use `require_admin` (platform_admin or super_admin) or `require_super_admin`, which read the role from the database: never from the token alone or from a request header.

## 2. Enums (`app/models/enums.py`)

```python
class LeadStatus(StrEnum):
    NEW = "new"; QUALIFIED = "qualified"; DISQUALIFIED = "disqualified"
    ENRICHED = "enriched"; NO_CONTACT = "no_contact"; QUEUED = "queued"
    CONTACTED = "contacted"; REPLIED = "replied"
    INTERESTED = "interested"; NOT_INTERESTED = "not_interested"
    WANTS_OFFER = "wants_offer"; WANTS_MANAGEMENT = "wants_management"
    LATER = "later"; WRONG_CONTACT = "wrong_contact"; OPTED_OUT = "opted_out"
    WON = "won"; LOST = "lost"

class ReplyIntent(StrEnum):
    INTERESTED = "interested"; NOT_INTERESTED = "not_interested"
    WANTS_OFFER = "wants_offer"; WANTS_MANAGEMENT = "wants_management"
    LATER = "later"; WRONG_CONTACT = "wrong_contact"; OPTED_OUT = "opted_out"
    QUESTION = "question"; OTHER = "other"

class AutonomyMode(StrEnum):
    APPROVE_ALL = "approve_all"; APPROVE_FIRST_TOUCH = "approve_first_touch"; AUTOPILOT = "autopilot"

class FirstTouchMode(StrEnum):
    ASSISTED = "assisted"           # the owner sends first touches/follow-ups from their own WhatsApp (wa.me link)
    API_TEMPLATE = "api_template"   # the agent sends approved templates through the Cloud API (demo / opted-in leads)

class AgentRunKind(StrEnum):
    ICP_BUILD = "icp_build"; SOURCING = "sourcing"; SCORING = "scoring"
    ENRICHMENT = "enrichment"; OUTREACH_TICK = "outreach_tick"; REPLY = "reply"; FEEDBACK = "feedback"
    SUPPORT = "support"             # the AI Support Assistant on the Support page (POST /support/ai-chat)

class AgentRunStatus(StrEnum):
    QUEUED = "queued"; RUNNING = "running"; SUCCEEDED = "succeeded"; FAILED = "failed"; CANCELLED = "cancelled"

class StepType(StrEnum):
    LLM_CALL = "llm_call"; TOOL_CALL = "tool_call"; EXTERNAL_API = "external_api"; DECISION = "decision"; ERROR = "error"

class ChannelType(StrEnum): WHATSAPP = "whatsapp"   # the only messaging channel (Cloud API or QR-linked)
class ContactType(StrEnum):
    MOBILE = "mobile"; LANDLINE = "landline"; EMAIL = "email"; WHATSAPP_LINK = "whatsapp_link"
    FACEBOOK = "facebook"; INSTAGRAM = "instagram"; WEBSITE = "website"
class MessageDirection(StrEnum): OUTBOUND = "outbound"; INBOUND = "inbound"
class MessageAuthor(StrEnum): AGENT = "agent"; HUMAN = "human"; LEAD = "lead"
class MessageKind(StrEnum): TEMPLATE = "template"; TEXT = "text"; ASSISTED = "assisted"   # assisted = sent by the owner via a wa.me link
class MessageStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"; APPROVED = "approved"; REJECTED = "rejected"
    AWAITING_MANUAL_SEND = "awaiting_manual_send"   # assisted: ready for the owner to send from their phone
    QUEUED = "queued"; SENT = "sent"; DELIVERED = "delivered"; READ = "read"
    FAILED = "failed"; RECEIVED = "received"; BLOCKED = "blocked"   # blocked = refused by a guardrail (opt-out, cap)
class OutreachPurpose(StrEnum): FIRST_TOUCH = "first_touch"; FOLLOWUP = "followup"; REPLY = "reply"
```

Intent → status mapping (used by the reply pipeline):
`interested→interested, not_interested→not_interested, wants_offer→wants_offer, wants_management→wants_management, later→later, wrong_contact→wrong_contact, opted_out→opted_out, question→replied, other→replied`.

## 3. Tables

| Table | Columns (besides id/created_at/updated_at) | Owner task |
|---|---|---|
| `tenants` | `name`, `suspended_at null`, `suspended_reason null` (moderation: blocks every user, stops the agent) | P0-2, moderation |
| `users` | `tenant_id`, `email` (unique, lowercase), `password_hash` (argon2), `full_name`, `role` ('owner'\|'member'\|'platform_admin'\|'super_admin'; admins live in the "NEXUS Platform" tenant), `banned_at null`, `banned_reason null` | P0-2, moderation |
| `business_settings` | `tenant_id` (unique), `company_name`, `website`, `description`, `ideal_customer_text text` (owner's own words about who they sell to), `products jsonb` (list of {name, description, price_range, min_order}), `target_regions jsonb` (list of {country default 'Egypt', governorate, cities[], lat float\|null, lng float\|null, radius_km float\|null (0–500)}; Egyptian governorates/cities are canonicalised via `geo_eg`, other names are kept as typed), `language` (free BCP-47-style code, 2–24 chars; default 'ar-EG'), `tone` ('friendly'\|'formal'), `allowed_offers text`, `max_discount_percent int default 0`, `autonomy_mode default 'approve_all'`, `first_touch_mode default 'assisted'` FirstTouchMode, `agent_enabled bool default false`, `daily_new_leads_target int default 30`, `daily_send_cap int default 20` (no longer enforced: there is no daily quota for writing or sending; kept for compatibility), `quiet_hours_start time default '10:00'`, `quiet_hours_end time default '20:00'`, `working_days int[] default {0,1,2,3,5,6}` (Mon=0 … Sun=6; default Sat–Thu), `score_threshold int default 6`, `sequence_steps jsonb default [{"day_offset":0,"purpose":"first_touch","template":"intro"},{"day_offset":3,"purpose":"followup","template":"followup"}]`, `demo_mode bool default false` (opt-in: off for every workspace since migration 0025, so messages go to the leads' real numbers; the seed-demo tenant switches it on), `demo_whitelist jsonb default []` (E.164 list), `onboarding_completed bool default false` | P0-2 (cols), P1-2 (API/UI) |
| `knowledge_files` | `tenant_id`, `filename`, `mime_type`, `size_bytes`, `storage_path`, `extracted_text text`, `char_count int`, `status` ('processing'\|'ready'\|'failed'), `error text` | P0-2, P1-1 |
| `icp_versions` | `tenant_id`, `version int`, `company_profile jsonb` (CompanyProfile), `icp jsonb` (ICP), `source` ('agent'\|'user'), `is_active bool`, `notes text`; unique(tenant_id, version) | P0-2, P1-3 |
| `agent_runs` | `tenant_id`, `kind` AgentRunKind, `status` AgentRunStatus, `trigger` ('manual'\|'schedule'\|'webhook'\|'chained'), `input jsonb`, `output_summary jsonb`, `error text`, `started_at`, `finished_at`, `total_input_tokens int`, `total_output_tokens int`, `total_cost_usd numeric(12,6)` | P0-2, P0-3 |
| `agent_steps` | `tenant_id`, `run_id` FK, `seq int`, `step_type` StepType, `name text`, `input jsonb`, `output jsonb`, `model text null`, `input_tokens int`, `output_tokens int`, `cache_read_tokens int`, `cost_usd numeric(12,6)`, `latency_ms int`, `lead_id uuid null` | P0-2, P0-3 |
| `search_queries` | `tenant_id`, `run_id`, `source text`, `query_text`, `region jsonb`, `results_count int` | P0-2, P2-1 |
| `leads` | `tenant_id`, `source text`, `source_ref text` (e.g. place_id), `name`, `category text`, `address`, `city`, `governorate`, `lat float`, `lng float`, `website`, `domain`, `google_maps_url`, `rating float`, `reviews_count int`, `raw jsonb`, `status` LeadStatus default 'new', `score int null`, `score_reasons jsonb` (list[str]), `disqualify_reason text`, `icp_version_id uuid null`, `sourcing_run_id uuid null`, `sequence_step int default 0`, `next_action_at timestamptz null`, `agent_paused bool default false`, `first_contacted_at`, `last_outbound_at`, `last_inbound_at`, `ref_code text` (short code for lead-initiated chats, from `new_ref_code()`; unique per tenant), `dedupe_key text`, `deleted_at timestamptz null` (set by DELETE `/leads/{id}`: the lead is hidden from every list, count, detail and agent job, but keeps its row, history, opt-out and `dedupe_key`, so sourcing never re-adds it); unique(tenant_id, dedupe_key) | P0-2, leads-crud |
| `contacts` | `tenant_id`, `lead_id`, `type` ContactType, `value` (normalized), `source` ('google_places'\|'website'\|'web_search'\|'manual'\|'lead_initiated'), `is_primary bool`, `confidence float`, `on_whatsapp bool null` (mobiles only: null = unknown, false = WhatsApp reported the number undeliverable (131026), true = a message to it was delivered; sending skips a mobile marked false; never set from demo-routed sends); unique(tenant_id, lead_id, type, value). Scraped contacts are filtered before saving (`services/contact_filter.select_contacts`): every phone number, at most 1 `whatsapp_link` (as `https://wa.me/<digits>`), 2 emails, 1 facebook, 1 instagram, 1 website, never platform pages or share links; `manual` / `lead_initiated` contacts are always kept | P0-2, find-phones, contact-filter |
| `channel_connections` | `tenant_id`, `channel` ChannelType, `status` ('connected'\|'error'\|'disconnected'), `config jsonb` (non-secret: phone_number_id, waba_id, display_phone_number), `secrets_encrypted text` (Fernet JSON), `last_checked_at`, `last_error`; unique(tenant_id, channel) | P0-2, P3-2 |
| `message_templates` | `tenant_id`, `channel`, `name` (Meta template name), `language` ('ar'), `category`, `purpose` ('intro'\|'followup'), `body_text`, `param_count int`, `status` ('approved'\|'pending'\|'rejected') | P0-2, P3-2 |
| `conversations` | `tenant_id`, `lead_id`, `channel`, `contact_value` (E.164 of the lead), `window_expires_at timestamptz null` (24h customer-service window) ; unique(tenant_id, lead_id, channel) | P0-2, P3-2 |
| `messages` | `tenant_id`, `conversation_id`, `lead_id`, `direction`, `channel`, `author` MessageAuthor, `kind` MessageKind, `purpose` OutreachPurpose null, `template_name null`, `template_params jsonb null`, `body text` (rendered text for display), `status` MessageStatus, `provider_message_id text unique null`, `error text`, `sent_at`, `approved_by_user_id null`, `reply_intent` ReplyIntent null (inbound only), `redirected_to text null` (demo), `agent_run_id null` | P0-2 |
| `demo_routes` | `tenant_id`, `test_phone` (E.164), `lead_id`; unique(tenant_id, test_phone) | P0-2, P3-2 |
| `lead_status_history` | `tenant_id`, `lead_id`, `from_status`, `to_status`, `reason text`, `actor` ('agent'\|'user'\|'system'), `actor_user_id null` | P0-2 |
| `lead_notes` | `tenant_id`, `lead_id`, `author_user_id`, `body` | P0-2 |
| `lead_outcomes` | `tenant_id`, `lead_id`, `outcome` ('won'\|'lost'), `value_egp numeric(14,2) null`, `reason text` | P0-2 |
| `notifications` | `tenant_id`, `lead_id null`, `kind` ('hot_lead'\|'wants_management'\|'wants_offer'\|'needs_approval'\|'channel_error'\|'run_failed'\|'admin_message'\|'support_reply'), `title`, `body`, `read_at null` (in-app only; `admin_message` = a warning from the NEXUS team; `support_reply` = an admin answered a support ticket) | P0-2, moderation, support |
| `abuse_flags` | `tenant_id`, `user_id null`, `lead_id null` (no FK: survives lead deletion), `lead_name null`, `source` ('lead_create'\|'simulated_reply'\|'support_chat': the newest message typed into the AI Support Assistant, checked by POST `/support/ai-chat`), `categories jsonb` (list of 'prompt_injection'\|'deception'\|'price_manipulation'\|'malicious_link'), `severity` ('low'\|'medium'\|'high'), `excerpt` (≤1000 chars), `details jsonb`, `status` ('open'\|'dismissed'\|'actioned'), `reviewed_by_user_id null`, `reviewed_at null`. Platform admins only; never exposed to tenant users | moderation |
| `moderation_actions` | `tenant_id` (target), `actor_user_id`, `actor_role`, `target_user_id null`, `flag_id null`, `action` ('warn'\|'ban'\|'unban'\|'suspend_tenant'\|'unsuspend_tenant'\|'dismiss'\|'admin_created'\|'admin_password_reset'\|'admin_disabled'\|'admin_enabled'), `message` | moderation |
| `support_tickets` | `tenant_id` (the customer workspace), `number bigint` (identity, unique; shown as #N), `created_by_user_id`, `subject` (≤200), `category` ('whatsapp'\|'leads'\|'agent'\|'account'\|'bug'\|'other'), `priority` ('low'\|'normal'\|'high'\|'urgent', default 'normal'; set by admins), `status` ('open'\|'in_progress'\|'waiting_customer'\|'resolved'\|'closed'), `assigned_admin_id null`, `last_message_at`, `last_message_by` ('customer'\|'admin'), `customer_read_at null`, `closed_at null` | support |
| `support_messages` | `tenant_id`, `ticket_id` FK (cascade), `author_user_id`, `author_side` ('customer'\|'admin'), `body` (≤5000, plain text, never sent to an LLM) | support |
| `learned_insights` | `tenant_id`, `version int`, `insights jsonb` (list[str]), `stats jsonb`, `is_active bool` | P0-2, P4-4 |

Note on `working_days`: Python `datetime.weekday()` numbering (Mon=0 … Sun=6). The default is Saturday–Thursday (Egyptian shops are usually closed or slow on Friday morning). The owner can change it.

## 4. Lead state machine (`app/core/lead_state.py`)

```python
ALLOWED: dict[LeadStatus, set[LeadStatus]] = {
  NEW: {QUALIFIED, DISQUALIFIED},
  QUALIFIED: {ENRICHED, NO_CONTACT, DISQUALIFIED},
  NO_CONTACT: {ENRICHED},                      # e.g. manual contact added
  ENRICHED: {QUEUED},
  QUEUED: {CONTACTED, ENRICHED},               # back to ENRICHED if the first message is rejected
  CONTACTED: {REPLIED, WON, LOST},
  REPLIED: {INTERESTED, NOT_INTERESTED, WANTS_OFFER, WANTS_MANAGEMENT, LATER, WRONG_CONTACT, WON, LOST},
  INTERESTED: {WANTS_OFFER, WANTS_MANAGEMENT, LATER, NOT_INTERESTED, WON, LOST, REPLIED},
  WANTS_OFFER: {INTERESTED, WANTS_MANAGEMENT, LATER, NOT_INTERESTED, WON, LOST, REPLIED},
  WANTS_MANAGEMENT: {INTERESTED, WANTS_OFFER, LATER, NOT_INTERESTED, WON, LOST, REPLIED},
  LATER: {CONTACTED, REPLIED, INTERESTED, NOT_INTERESTED, WON, LOST},
  NOT_INTERESTED: {REPLIED, LOST},
  WRONG_CONTACT: {ENRICHED, LOST},
  WON: set(), LOST: {REPLIED}, OPTED_OUT: set(),
}
# Any non-terminal status may go to OPTED_OUT. Classified statuses may go back to REPLIED on a new inbound message.

async def transition(session, lead: Lead, to: LeadStatus, *, reason: str, actor: Literal["agent","user","system"],
                     actor_user_id: UUID | None = None, force: bool = False) -> None
    # raises InvalidTransition unless allowed (force=True only for actor="user"); writes lead_status_history.
```

## 5. Core helpers (signatures are fixed)

```python
# app/core/tracing.py
class RunContext:
    run_id: UUID; tenant_id: UUID; kind: AgentRunKind
    async def step(self, step_type: StepType, name: str, *, input: Any = None, output: Any = None,
                   model: str | None = None, input_tokens: int = 0, output_tokens: int = 0,
                   cache_read_tokens: int = 0, cost_usd: float = 0.0, latency_ms: int = 0,
                   lead_id: UUID | None = None) -> None
@asynccontextmanager
async def agent_run(tenant_id: UUID, kind: AgentRunKind, *, trigger: str, input: dict,
                    run_id: UUID | None = None) -> AsyncIterator[RunContext]
    # opens its own DB session for trace rows; marks succeeded/failed; aggregates tokens and cost on exit.
    # If run_id is given (a row pre-created with status=queued by an API endpoint), that row is reused.
async def create_queued_run(session, tenant_id: UUID, kind: AgentRunKind, *, trigger: str, input: dict) -> UUID

# app/core/crypto.py
def encrypt_json(data: dict) -> str; def decrypt_json(token: str) -> dict

# app/core/phones.py   (P2-2)
def normalize_eg_phone(raw: str) -> str | None        # → E.164 or None
def is_eg_mobile(e164: str) -> bool                    # +20 10/11/12/15 + 8 digits

# app/core/tenancy.py
async def get_settings_for(session, tenant_id) -> BusinessSettings
```

`app/core/refcodes.py` (P0-2): `def new_ref_code() -> str` — 6 characters from an alphabet without look-alikes
(no 0/O/1/I/L), used as the default for `leads.ref_code`.

## 6. LLM layer (`app/agents/llm.py`, P0-3)

```python
class ModelTier(StrEnum): SMART = "smart"; FAST = "fast"   # → settings.LLM_MODEL_SMART / LLM_MODEL_FAST
Effort = Literal["low", "medium", "high"]

async def llm_structured(run: RunContext, *, name: str, tier: ModelTier, system: str,
                         user: str, output_model: type[T], cached_context: str | None = None,
                         effort: Effort = "medium", max_tokens: int = 8000,
                         lead_id: UUID | None = None) -> T
    # system + cached_context form a cached prefix; user is the volatile part.
    # Sends the output_model's JSON schema; validates the answer with Pydantic (one retry on invalid JSON);
    # checks the finish reason; retries 429/5xx with backoff; records one agent_step.

@dataclass
class ToolSpec:
    name: str; description: str; input_model: type[BaseModel]
    handler: Callable[[BaseModel], Awaitable[dict]]   # bound server-side to tenant+lead

@dataclass
class ToolLoopResult:
    final_text: str; tool_calls: list[dict]; iterations: int; stopped_reason: str

async def llm_tool_loop(run: RunContext, *, name: str, tier: ModelTier, system: str,
                        messages: list[dict], tools: list[ToolSpec], cached_context: str | None = None,
                        effort: Effort = "medium", max_iterations: int = 6,
                        lead_id: UUID | None = None) -> ToolLoopResult
    # tool_choice=auto; tool inputs validated with Pydantic; records an llm_call step per model turn and a
    # tool_call step per tool.

class LLMRefused(Exception): ...
class LLMOutputTruncated(Exception): ...
```
When `USE_MOCK_LLM=true`: `llm_structured` returns a deterministic instance built from `output_model` (polyfactory, seeded by `name`) unless a fixture exists at `backend/tests/fixtures/llm/<name>.json`. `llm_tool_loop` returns a fixed result with no tool calls.

Cost is computed from the token usage with a price table in `app/agents/pricing.py` (USD per 1M tokens: input, output, cached input), keyed by model id. For a model used on a free tier, the table holds the provider's **paid** list price, so reports show what the same work would cost at scale (labelled "estimated"). Unknown model → cost 0 and a warning in the log.

### Provider adapters (`app/adapters/llm/`, P0-3)
`llm.py` never talks to a provider directly; it calls the provider chosen by `settings.LLM_PROVIDER`:
```python
class LLMUsage(BaseModel):
    input_tokens: int; output_tokens: int; cached_input_tokens: int = 0

class LLMResult(BaseModel):
    text: str | None                     # final text (None when the model only called tools)
    tool_calls: list[dict]               # [{"id", "name", "arguments": dict}]
    finish: Literal["stop", "tool_calls", "length", "refused"]
    usage: LLMUsage; model: str; raw: dict  # raw = provider response, for the trace

class LLMProvider(Protocol):
    name: str
    async def complete(self, *, model: str, system: str, cached_context: str | None,
                       messages: list[dict], effort: Effort, max_tokens: int,
                       json_schema: dict | None = None, tools: list[dict] | None = None) -> LLMResult: ...

def get_llm_provider() -> LLMProvider     # app/adapters/llm/__init__.py; reads settings.LLM_PROVIDER
```
- `openai_compatible` (the default): one adapter for every provider with an OpenAI-compatible Chat Completions
  endpoint (e.g. Google Gemini, Groq, OpenRouter, a local Ollama, OpenAI). Configured only through `LLM_BASE_URL`,
  `LLM_API_KEY`, `LLM_MODEL_SMART`, `LLM_MODEL_FAST`.
- Other providers (e.g. a native Anthropic adapter) can be added later as another module implementing `LLMProvider`.
  No agent code changes.
- Messages use one neutral shape: `{"role": "user"|"assistant", "content": str}` plus
  `{"role": "assistant", "tool_calls": [...]}` and `{"role": "tool", "tool_call_id": str, "content": str}`.

## 7. Adapter interfaces (`app/adapters/base.py`, P0-1)

```python
class RegionFilter(BaseModel):
    governorate: str; cities: list[str] = []; lat: float | None = None; lng: float | None = None; radius_m: int | None = None

class PlaceResult(BaseModel):
    source: str; source_ref: str; name: str; category: str | None = None
    address: str | None = None; city: str | None = None; governorate: str | None = None
    lat: float | None = None; lng: float | None = None
    phone_national: str | None = None; phone_international: str | None = None
    website: str | None = None; google_maps_url: str | None = None
    rating: float | None = None; reviews_count: int | None = None
    business_status: str | None = None; types: list[str] = []; raw: dict = {}

class SearchSource(Protocol):
    name: str
    async def search(self, query: str, *, region: RegionFilter, max_results: int = 20) -> list[PlaceResult]: ...

class ContactCandidate(BaseModel):
    type: ContactType; value: str; source: str; confidence: float = 0.5

class Enricher(Protocol):
    name: str
    async def enrich(self, *, lead_name: str, website: str | None, known: list[ContactCandidate],
                     place_id: str | None = None, area: str | None = None) -> list[ContactCandidate]: ...
    # place_id / area: passed only by the find-phones job (P3-1 enrichment passes None). area = the lead's city /
    # governorate. The places_details enricher (official Places API Place Details, never page scraping) acts only
    # when place_id is set and `known` has no phone. The web_phone_search enricher (built by
    # registry.get_phone_web_search from the Super Admin's google_search / facebook / instagram search source key;
    # None in mock mode or without a key) searches Google results, including the business's Facebook and Instagram
    # pages, for an Egyptian mobile and keeps it only when the same result names the business (source 'web_search',
    # confidence 0.5). Facebook / Instagram / Google Maps pages are never fetched or scraped directly.

class SendResult(BaseModel):
    ok: bool; provider_message_id: str | None = None; error: str | None = None

class TemplateInfo(BaseModel):
    name: str; language: str; category: str; status: str; body_text: str; param_count: int

class InboundMessage(BaseModel):
    channel: ChannelType; account_ref: str   # WhatsApp phone_number_id that received it
    from_phone: str; provider_message_id: str; text: str; timestamp: datetime; raw: dict = {}

class StatusUpdate(BaseModel):
    provider_message_id: str; status: MessageStatus; error: str | None = None; timestamp: datetime

class ChannelAdapter(Protocol):
    channel: ChannelType
    async def send_template(self, *, to: str, template_name: str, language: str, params: list[str]) -> SendResult: ...
    async def send_text(self, *, to: str, body: str) -> SendResult: ...
    async def check_connection(self) -> tuple[bool, str]: ...
    async def list_templates(self) -> list[TemplateInfo]: ...
```

`app/adapters/registry.py`:
```python
def get_search_source(name: str = "google_places") -> SearchSource
def get_enrichers() -> list[Enricher]
async def get_channel(session, tenant_id: UUID, channel: ChannelType) -> ChannelAdapter   # raises ChannelNotConnected
```
All of them return mocks when `USE_MOCK_ADAPTERS=true`. The mock channel records sent messages in memory and exposes `simulate_inbound(...)` for tests.

## 8. Domain schemas (`app/schemas/agent_io.py`)

```python
class Product(BaseModel): name: str; description: str = ""; price_range: str | None = None; min_order: str | None = None
class FAQ(BaseModel): q: str; a: str
class CompanyProfile(BaseModel):
    company_name: str; one_liner: str; products: list[Product]; differentiators: list[str]
    target_customer_summary: str; allowed_offers: str = ""; max_discount_percent: int = 0
    faqs: list[FAQ] = []; tone: str = "friendly"; language: str = "ar-EG"

class RegionTarget(BaseModel): governorate: str; cities: list[str] = []
class ICP(BaseModel):
    summary: str
    target_business_types: list[str]            # Arabic + English phrasings, e.g. "kids clothing store" and its Arabic form
    include_keywords: list[str]; exclude_keywords: list[str]
    google_place_types: list[str] = []          # e.g. ["clothing_store", "baby_store"]
    regions: list[RegionTarget]
    business_size: Literal["micro", "small", "medium", "large", "any"] = "any"
    must_have: list[str]; nice_to_have: list[str]; disqualifiers: list[str]
    value_proposition: str; pain_points: list[str]; outreach_angle: str
    language: str = "ar-EG"

class GeneratedQuery(BaseModel): query: str; region: RegionTarget; rationale: str
class QueryPlan(BaseModel): queries: list[GeneratedQuery]          # 5–15 queries

class LeadScore(BaseModel):
    lead_ref: str                    # the lead id as a string
    score: int                       # 0..10
    fit: Literal["fit", "partial", "not_fit"]
    reasons: list[str]               # 1–4 short reasons
    disqualify_reason: str | None = None
class LeadScoreBatch(BaseModel): scores: list[LeadScore]

class AssistedMessage(BaseModel):     # assisted mode: free text the owner sends from their own WhatsApp
    text: str                        # Egyptian Arabic, ≤ 500 chars, ends with the company website line if the company has a website (no wa.me assistant link)
    rationale: str

class PersonalizedOpening(BaseModel):
    template_params: list[str]       # exactly param_count items; no newlines/tabs; ≤ 60 chars each
    preview_text: str                # rendered message for the approval UI
    rationale: str

class ReplyClassification(BaseModel):
    intent: ReplyIntent; confidence: float; summary: str
    requested_discount_percent: int | None = None
    asks_for_human: bool = False; language: str = "ar-EG"
```

## 9. Services shared across tasks (signatures fixed; owner implements)

```python
# app/services/messaging.py  (P3-2)
async def create_outbound(session, *, tenant_id, lead_id, purpose: OutreachPurpose, kind: MessageKind,
                          body: str, template_name: str | None = None, template_params: list[str] | None = None,
                          author: MessageAuthor = MessageAuthor.AGENT, needs_approval: bool,
                          agent_run_id: UUID | None = None) -> Message
    # status = pending_approval if needs_approval else queued (and enqueues job_send_message).
    # Refuses (status=blocked) if the lead is opted_out.
    # kind=ASSISTED: status = awaiting_manual_send, never enqueued, needs_approval ignored (the owner sends it).
async def mark_sent_manually(session, *, tenant_id, message_id, user_id) -> Message
    # assisted only: awaiting_manual_send → sent (sent_at=now), then outreach.on_message_sent(session, message).
def build_wa_link(phone_e164: str, text: str) -> str
    # https://wa.me/<digits>?text=<url-encoded text>. In demo_mode the phone is resolve_demo_target(...).
def assistant_link(settings, connection, lead) -> str | None
    # wa.me link to the tenant's own Cloud API number with a pre-filled Egyptian Arabic text that ends with
    # "#<lead.ref_code>"; None when no WhatsApp number is connected.
async def approve_message(session, *, tenant_id, message_id, user_id, edited_params: list[str] | None = None,
                          edited_body: str | None = None) -> Message
async def reject_message(session, *, tenant_id, message_id, user_id) -> Message
async def send_message(message_id: UUID) -> None
    # job body: checks opt-out, the 24h window for free text, demo redirect, then calls the adapter and updates the status.
def resolve_demo_target(settings, lead_id) -> str | None   # whitelisted phone (writes demo_routes)

# app/services/autonomy.py  (P3-3)
def needs_approval(settings: BusinessSettings, purpose: OutreachPurpose) -> bool
    # approve_all → True for all; approve_first_touch → True only for FIRST_TOUCH; autopilot → False

# app/services/notifications.py  (P3-4 minimal, P4-2 full)
async def notify_owner(session, *, tenant_id, kind: str, title: str, body: str, lead_id: UUID | None = None) -> None

# app/services/knowledge.py  (P1-1)
async def get_knowledge_text(session, tenant_id, max_chars: int = 120_000) -> str   # concatenated ready files
async def search_knowledge(session, tenant_id, query: str, k: int = 5) -> list[str] # keyword/paragraph search

# app/services/icp_service.py  (P1-3)
async def get_active_icp(session, tenant_id) -> IcpVersion | None

# app/services/insights.py  (stub in P2-3 returns []; real in P4-4)
async def get_active_insights(session, tenant_id) -> list[str]
```

## 10. Jobs (`app/workers/jobs/*.py`; names fixed)

| Job | Args | Owner | Chains to |
|---|---|---|---|
| `job_build_icp` | tenant_id, run_id=None, then_source=False (true after onboarding: queues the first sourcing run when the ICP is ready) | P1-3, setup-kickoff | — |
| `job_run_sourcing` | tenant_id, max_results, run_id=None | P2-2 (orchestration), P2-1 (query+search) | `job_score_leads`, `job_find_missing_phones` |
| `job_score_leads` | tenant_id, run_id | P2-3 | `job_enrich_leads` |
| `job_enrich_leads` | tenant_id, lead_ids | P3-1 | `job_outreach_tenant` (when a lead became `enriched`) |
| `job_find_missing_phones` | tenant_id, lead_ids=None, use_places=True, trigger="chained" (run kind `enrichment`; automatic only, no endpoint: `job_run_sourcing` queues it with the new leads that have no mobile and use_places=False, because Text Search just returned the same phone fields; `job_daily_cycle` queues it per tenant with trigger="schedule" and `_job_id` `daily-phones:{tenant_id}:{day}`. A lead is searched again at most every 7 days, recorded in `lead.raw.phone_search`) | find-phones | `job_outreach_tenant` (when a phone was found) |
| `job_outreach_tick` | (cron every 5 min, every tenant with settings; no sending window and no daily quota for writing; skips suspended tenants; with `agent_enabled=false` every message it writes waits for approval) | P3-3 | `job_send_message` |
| `job_outreach_tenant` | tenant_id (one outreach pass, at most 25 leads; queues itself again while more are due) | auto-draft | `job_send_message` |
| `job_outreach_lead_added` | tenant_id, lead_id, user_id=None (a hand-added `new` lead with a mobile moves `new → qualified → enriched` through `transition`, actor `user`, then one outreach pass) | auto-draft | `job_outreach_tenant` |
| `job_send_message` | message_id | P3-2 | — |
| `job_handle_inbound` | message_id | P3-4 (stub by P3-2) | — |
| `job_daily_cycle` | (cron 09:00 Africa/Cairo) | P2-2 | `job_run_sourcing`, `job_find_missing_phones` per enabled tenant |
| `job_feedback` | tenant_id | P4-4 | — |

Enqueue helper: `app/workers/queue.py: async def enqueue(job_name: str, **kwargs) -> str`.

## 11. API routes (all under `/api/v1`)

| Method & path | Purpose | Owner |
|---|---|---|
| POST `/auth/register` {email, password, full_name, company_name} | create tenant + owner + default settings | P0-4 |
| POST `/auth/login`, POST `/auth/logout`, GET `/auth/me` | | P0-4 |
| GET/PUT `/settings` ; GET `/settings/geo` (governorates + cities constant). When PUT moves `onboarding_completed` false → true, the first ICP build is queued (trigger `chained`) and, once it succeeds, the first sourcing run (trigger `chained`); a queue failure never fails the save | business settings | P1-2, setup-kickoff |
| POST `/knowledge` (multipart), GET `/knowledge`, DELETE `/knowledge/{id}` | files | P1-1 |
| POST `/icp/generate` → {run_id} ; GET `/icp/active` ; GET `/icp/versions` ; PUT `/icp/active` {company_profile, icp, notes} → new version source=user | | P1-3 (API), P1-4 (UI) |
| POST `/runs/sourcing` {max_results?} → {run_id} | "Run agent now" | P2-2 |
| GET `/runs?kind=&page=` ; GET `/runs/{id}` (with steps) | Agent Activity | P0-3 (API), P2-4 (UI) |
| GET `/leads?status=&min_score=&q=&governorate=&sourcing_run_id=&sort=&page=` ; GET `/leads/stats` (counts per status) ; GET `/leads/{id}` (contacts, messages, history, notes, outcome, `window_expires_at`, `can_send_direct`: a manual message goes out now because the 24h window is open or the WhatsApp is QR-linked) | | P2-4 list + stats, P4-1 detail |
| POST `/leads` {name, phone, category?, address?, city?, governorate?, website?} → 201 lead summary (source `manual`, status `new`; `phone` is required, must be an Egyptian mobile (422 `not_a_mobile` for a landline) and becomes the primary mobile contact; 409 `duplicate_lead` when the dedupe key or mobile is already known; queues `job_outreach_lead_added`, so the lead's first message is written and waits for approval) ; DELETE `/leads/{id}` → 204 (sets `deleted_at`, pauses the agent, clears `next_action_at`; 404 if already hidden) | add / delete leads by hand | leads-crud |
| PATCH `/leads/{id}` {status?, agent_paused?} ; POST `/leads/{id}/notes` ; POST `/leads/{id}/outcome` {outcome, value_egp?, reason?} ; POST `/leads/{id}/contacts` {type, value} | CRM actions | P4-1 |
| POST `/leads/{id}/messages` {body} → 201 message (`wa_link` field, null unless assisted) | manual WhatsApp message: inside the 24h window, or at any time when the WhatsApp is QR-linked, a TEXT sent through the channel; otherwise an ASSISTED message (`awaiting_manual_send`, purpose `reply`) whose `wa_link` opens the owner's own WhatsApp (demo-routed), finished with `/outreach/messages/{id}/mark-sent`; 409 `demo_whitelist_empty` / `no_mobile` when no link can be built; opted-out leads are refused. GET `/leads/{id}` also returns `wa_link` on its awaiting_manual_send messages | P4-1, manual-assisted |
| GET `/leads/export.xlsx` | Excel export | P4-1 |
| GET `/outreach/queue` ; POST `/outreach/messages/{id}/approve` {params?, body?} ; POST `/outreach/messages/{id}/reject` ; POST `/outreach/approve-bulk` {ids} | approvals | P3-3 |
| GET `/outreach/assisted` (awaiting_manual_send messages + `wa_link`) ; POST `/outreach/messages/{id}/mark-sent` ; skip = `/reject` | assisted sending | P3-3 |
| POST `/outreach/leads/{id}/draft` → {text, rationale, purpose: 'first_touch'\|'followup', run_id} | "Write with AI": the message personalizer writes the next message for one lead (any status; opted-out → 400 `opted_out`; no active ICP → 400 `no_active_icp`; model failure → 502 `ai_error`). Traced as an `outreach_tick` run; nothing is saved or sent, no status change, no daily-cap use | lead page AI draft |
| GET `/channels` ; PUT `/channels/whatsapp` {phone_number_id, waba_id, access_token} ; POST `/channels/whatsapp/test` {to} ; POST `/channels/whatsapp/templates/sync` ; DELETE `/channels/whatsapp` (a QR-linked number is also logged out of the gateway, so a new QR scan can link another number) | | P3-2, setup-kickoff |
| GET/POST `/webhooks/whatsapp` | Meta webhook (verify + events) | P3-2 |
| GET `/notifications` ; POST `/notifications/{id}/read` ; POST `/notifications/read-all` | | P4-2 |
| GET `/dashboard` | home summary | P4-2 |
| GET `/reports/summary?from=&to=` ; `/reports/funnel` ; `/reports/segments?by=governorate\|category\|score_band` ; `/reports/costs` ; `/reports/timeseries?metric=` | | P4-3 |
| GET `/insights` ; POST `/insights/run` ; POST `/insights/{id}/deactivate` | feedback loop | P4-4 |
| GET `/admin/moderation/summary` ; GET `/admin/moderation/flags?status=open\|dismissed\|actioned\|all&severity=&page=&page_size=` ; GET `/admin/moderation/flags/{id}` (+ user, workspace, other flags, history) ; POST `/admin/moderation/flags/{id}/dismiss` {note?} ; POST `/admin/moderation/users/{id}/warn` {message, flag_id?} (→ `admin_message` notification) ; POST `/admin/moderation/users/{id}/ban` {reason, flag_id?} | moderation, platform_admin + super_admin (admins cannot be banned: 403) | moderation |
| POST `/admin/moderation/users/{id}/unban` {reason?} ; POST `/admin/moderation/tenants/{id}/suspend` {reason, flag_id?} (also sets `agent_enabled=false`) ; POST `/admin/moderation/tenants/{id}/unsuspend` {reason?} ; GET `/admin/moderation/actions?page=` (audit log) | moderation, super_admin only (the platform tenant cannot be suspended) | moderation |
| GET `/admin/admins` → {items: [{id, email, full_name, role, created_at, disabled_at, disabled_reason, is_you}]} ; POST `/admin/admins` {email, full_name} → 201 {admin, temporary_password} (creates a `platform_admin`; 409 `email_in_use`) ; POST `/admin/admins/{id}/reset-password` → {admin, temporary_password} ; POST `/admin/admins/{id}/disable` {reason} ; POST `/admin/admins/{id}/enable` | super_admin only; only `platform_admin` targets (Super Admins are managed on the server with `python -m app.cli.create_admin`); each change is logged in `moderation_actions` | admin accounts |
| GET `/support/tickets?status=active\|closed\|all&page=&page_size=` → {items, total, page, page_size} (each with `has_new_reply`) ; POST `/support/tickets` {subject, category, body} → 201 ticket detail (409 `too_many_open_tickets` past 10 unresolved per workspace) ; GET `/support/tickets/{id}` (ticket + messages; marks admin replies read) ; POST `/support/tickets/{id}/messages` {body} → 201 message (a resolved/closed/waiting ticket goes back to `open`) ; POST `/support/tickets/{id}/close` | customer support, tenant users only (admins: 403); every query filters by the caller's tenant (another workspace's ticket: 404) | support |
| GET `/admin/support/tickets?status=active\|open\|in_progress\|waiting_customer\|resolved\|closed\|all&priority=&needs_reply=&mine=&q=&page=&page_size=` → {items, total, page, page_size, counts: {active, needs_reply, urgent, mine}} (`active` = not resolved/closed; `needs_reply` = the customer wrote last; `q` matches subject, #number, workspace or requester email) ; GET `/admin/support/tickets/{id}` (ticket + workspace + requester + messages) ; POST `/admin/support/tickets/{id}/messages` {body, status?} → 201 message (status defaults to `waiting_customer`; sends a `support_reply` notification to the workspace) ; PATCH `/admin/support/tickets/{id}` {status?, priority?, assign?: 'me'\|'none'} | support inbox, platform_admin + super_admin | support |
| GET `/admin/overview` → {workspaces_total, workspaces_new_7d, workspaces_active_7d, workspaces_suspended, agents_enabled, whatsapp_connected, users_total, users_banned, leads_total, leads_new_7d, messages_sent_7d, messages_received_7d, runs_7d, runs_failed_7d, llm_cost_usd_30d, open_flags, open_high_flags, daily[14]: {day, signups, messages_sent, messages_received}, recent_signups[], attention[]: {id, name, reasons[]}} ; GET `/admin/customers?q=&status=all\|active\|suspended&page=&page_size=` → {items: [{id, name, company_name, created_at, suspended_at, owner, users_count, onboarding_completed, agent_enabled, whatsapp_status, leads_count, messages_7d, last_activity_at, open_flags}], total, page, page_size} ; GET `/admin/customers/{tenant_id}` → {workspace, settings, users[], usage, channels[], flags[10], history[20]} | platform_admin and super_admin, read-only; the NEXUS Platform workspace is never listed (404); actions go through `/admin/moderation/*` | admin dashboard |

## 12. Demo routing (P3-2)
Demo routing is opt-in (`demo_mode` defaults to false). When `settings.demo_mode` is true, `send_message` sends to `resolve_demo_target(...)` instead of the lead's number:
- It picks the whitelisted phone that has been unused for longest (or the one already routed to this lead), upserts `demo_routes(test_phone → lead_id)`, and stores it in `messages.redirected_to`.
- An inbound message from a whitelisted phone is attributed to `demo_routes[test_phone].lead_id`.
- If the whitelist is empty, sending is blocked (`status=blocked`, error `demo_whitelist_empty`).
- Assisted messages follow the same rule: in demo mode their `wa_link` opens a chat with the whitelisted phone, never the lead's real number.

### Lead-initiated chats (assisted mode)
An inbound message from an unknown number that contains `#<ref_code>` of one of the tenant's leads is attributed to that lead:
add the number as a MOBILE contact (source `lead_initiated`), create the conversation, open the 24h window, then continue as a normal inbound message.
Lead-initiated conversations are what WhatsApp's rules expect, and they cost nothing to receive.

## 13. Environment variables (`.env.example`)
```
DATABASE_URL=postgresql+asyncpg://app:app@localhost:5432/app
REDIS_URL=redis://localhost:6379/0
JWT_SECRET=change-me
ENCRYPTION_KEY=                      # Fernet key: python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
PUBLIC_BASE_URL=https://<your-tunnel>.trycloudflare.com
USE_MOCK_ADAPTERS=true
USE_MOCK_LLM=true
LLM_PROVIDER=openai_compatible       # which adapter in app/adapters/llm/ to use
LLM_BASE_URL=                        # the provider's OpenAI-compatible endpoint (see docs/setup-accounts.md)
LLM_API_KEY=
LLM_MODEL_SMART=                     # model for reasoning and writing
LLM_MODEL_FAST=                      # cheaper/faster model for bulk scoring and classification
LLM_MAX_CONCURRENCY=2                # free tiers are rate-limited
GOOGLE_PLACES_API_KEY=
WHATSAPP_APP_SECRET=                 # Meta app secret (webhook signature)
WHATSAPP_VERIFY_TOKEN=               # any random string, same as in the Meta dashboard
WHATSAPP_GRAPH_VERSION=              # check Meta docs for the current version, e.g. v2x.0
UPLOAD_DIR=./data/uploads
```
