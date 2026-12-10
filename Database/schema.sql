--
-- PostgreSQL database dump
--

\restrict dAUiKy5hR9J6hofonb7qfRhQv8K9wvuefWmtsJFRnXoROcFNlU4TnnNLgwGSb87

-- Dumped from database version 16.16 (Debian 16.16-1.pgdg13+1)
-- Dumped by pg_dump version 16.16 (Debian 16.16-1.pgdg13+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: abuse_flags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.abuse_flags (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    user_id uuid,
    lead_id uuid,
    lead_name text,
    source text NOT NULL,
    categories jsonb DEFAULT '[]'::jsonb NOT NULL,
    severity text NOT NULL,
    excerpt text NOT NULL,
    details jsonb DEFAULT '{}'::jsonb NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    reviewed_by_user_id uuid,
    reviewed_at timestamp with time zone,
    CONSTRAINT ck_abuse_flags_severity_valid CHECK ((severity = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text]))),
    CONSTRAINT ck_abuse_flags_source_valid CHECK ((source = ANY (ARRAY['lead_create'::text, 'simulated_reply'::text, 'support_chat'::text]))),
    CONSTRAINT ck_abuse_flags_status_valid CHECK ((status = ANY (ARRAY['open'::text, 'dismissed'::text, 'actioned'::text])))
);


--
-- Name: agent_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_runs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    kind text NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    trigger text NOT NULL,
    input jsonb DEFAULT '{}'::jsonb NOT NULL,
    output_summary jsonb,
    error text,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    total_input_tokens integer DEFAULT 0 NOT NULL,
    total_output_tokens integer DEFAULT 0 NOT NULL,
    total_cost_usd numeric(12,6) DEFAULT '0'::numeric NOT NULL,
    CONSTRAINT ck_agent_runs_ck_agent_runs_kind_valid CHECK ((kind = ANY (ARRAY['icp_build'::text, 'sourcing'::text, 'scoring'::text, 'enrichment'::text, 'outreach_tick'::text, 'reply'::text, 'feedback'::text]))),
    CONSTRAINT ck_agent_runs_ck_agent_runs_status_valid CHECK ((status = ANY (ARRAY['queued'::text, 'running'::text, 'succeeded'::text, 'failed'::text, 'cancelled'::text]))),
    CONSTRAINT ck_agent_runs_ck_agent_runs_trigger_valid CHECK ((trigger = ANY (ARRAY['manual'::text, 'schedule'::text, 'webhook'::text, 'chained'::text]))),
    CONSTRAINT ck_agent_runs_kind_valid CHECK ((kind = ANY (ARRAY['icp_build'::text, 'sourcing'::text, 'scoring'::text, 'enrichment'::text, 'outreach_tick'::text, 'reply'::text, 'feedback'::text, 'support'::text])))
);


--
-- Name: agent_steps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.agent_steps (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    run_id uuid NOT NULL,
    seq integer NOT NULL,
    step_type text NOT NULL,
    name text NOT NULL,
    input jsonb,
    output jsonb,
    model text,
    input_tokens integer DEFAULT 0 NOT NULL,
    output_tokens integer DEFAULT 0 NOT NULL,
    cache_read_tokens integer DEFAULT 0 NOT NULL,
    cost_usd numeric(12,6) DEFAULT '0'::numeric NOT NULL,
    latency_ms integer DEFAULT 0 NOT NULL,
    lead_id uuid,
    CONSTRAINT ck_agent_steps_ck_agent_steps_step_type_valid CHECK ((step_type = ANY (ARRAY['llm_call'::text, 'tool_call'::text, 'external_api'::text, 'decision'::text, 'error'::text])))
);


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: billing_coupons; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.billing_coupons (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    percent_off integer DEFAULT 10 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: billing_invoices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.billing_invoices (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    invoice_number text NOT NULL,
    plan_slug text NOT NULL,
    plan_name text NOT NULL,
    subtotal_usd numeric(10,2) DEFAULT '0'::numeric NOT NULL,
    discount_usd numeric(10,2) DEFAULT '0'::numeric NOT NULL,
    coupon_code text,
    total_usd numeric(10,2) DEFAULT '0'::numeric NOT NULL,
    gateway_fee_usd numeric(10,2) DEFAULT '0'::numeric NOT NULL,
    gateway text DEFAULT 'stripe'::text NOT NULL,
    status text DEFAULT 'paid'::text NOT NULL,
    external_id text DEFAULT ''::text NOT NULL,
    paid_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_billing_invoices_ck_billing_invoices_gateway CHECK ((gateway = ANY (ARRAY['stripe'::text, 'paypal'::text]))),
    CONSTRAINT ck_billing_invoices_ck_billing_invoices_status CHECK ((status = ANY (ARRAY['paid'::text, 'open'::text, 'void'::text])))
);


--
-- Name: billing_payment_methods; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.billing_payment_methods (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    gateway text NOT NULL,
    label text NOT NULL,
    brand text DEFAULT 'Visa'::text NOT NULL,
    last4 text DEFAULT '4242'::text NOT NULL,
    exp_month integer DEFAULT 12 NOT NULL,
    exp_year integer DEFAULT 2028 NOT NULL,
    is_default boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_billing_payment_methods_ck_billing_payment_methods_gateway CHECK ((gateway = ANY (ARRAY['stripe'::text, 'paypal'::text])))
);


--
-- Name: billing_subscriptions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.billing_subscriptions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    plan_slug text NOT NULL,
    plan_name text NOT NULL,
    amount_usd numeric(10,2) DEFAULT '0'::numeric NOT NULL,
    discount_percent integer DEFAULT 0 NOT NULL,
    coupon_code text,
    gateway text DEFAULT 'stripe'::text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    auto_renew boolean DEFAULT true NOT NULL,
    subscribed_at timestamp with time zone DEFAULT now() NOT NULL,
    next_billing_at timestamp with time zone DEFAULT (now() + '30 days'::interval) NOT NULL,
    cancelled_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    external_customer_id text DEFAULT ''::text NOT NULL,
    external_subscription_id text DEFAULT ''::text NOT NULL,
    CONSTRAINT ck_billing_subscriptions_ck_billing_subscriptions_gateway CHECK ((gateway = ANY (ARRAY['stripe'::text, 'paypal'::text]))),
    CONSTRAINT ck_billing_subscriptions_ck_billing_subscriptions_status CHECK ((status = ANY (ARRAY['active'::text, 'cancelled'::text, 'past_due'::text])))
);


--
-- Name: business_settings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.business_settings (
    tenant_id uuid NOT NULL,
    company_name text DEFAULT ''::text NOT NULL,
    website text,
    description text DEFAULT ''::text NOT NULL,
    ideal_customer_text text DEFAULT ''::text NOT NULL,
    products jsonb DEFAULT '[]'::jsonb NOT NULL,
    target_regions jsonb DEFAULT '[]'::jsonb NOT NULL,
    language text DEFAULT 'ar-EG'::text NOT NULL,
    tone text DEFAULT 'friendly'::text NOT NULL,
    allowed_offers text DEFAULT ''::text NOT NULL,
    max_discount_percent integer DEFAULT 0 NOT NULL,
    autonomy_mode text DEFAULT 'approve_all'::text NOT NULL,
    first_touch_mode text DEFAULT 'assisted'::text NOT NULL,
    agent_enabled boolean DEFAULT false NOT NULL,
    daily_new_leads_target integer DEFAULT 30 NOT NULL,
    daily_send_cap integer DEFAULT 20 NOT NULL,
    quiet_hours_start time without time zone DEFAULT '10:00:00'::time without time zone NOT NULL,
    quiet_hours_end time without time zone DEFAULT '20:00:00'::time without time zone NOT NULL,
    working_days integer[] DEFAULT '{0,1,2,3,5,6}'::integer[] NOT NULL,
    score_threshold integer DEFAULT 6 NOT NULL,
    sequence_steps jsonb DEFAULT '[{"purpose": "first_touch", "template": "intro", "day_offset": 0}, {"purpose": "followup", "template": "followup", "day_offset": 3}]'::jsonb NOT NULL,
    demo_mode boolean DEFAULT false NOT NULL,
    demo_whitelist jsonb DEFAULT '[]'::jsonb NOT NULL,
    onboarding_completed boolean DEFAULT false NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_business_settings_autonomy_mode_valid CHECK ((autonomy_mode = ANY (ARRAY['approve_all'::text, 'approve_first_touch'::text, 'autopilot'::text]))),
    CONSTRAINT ck_business_settings_first_touch_mode_valid CHECK ((first_touch_mode = ANY (ARRAY['assisted'::text, 'api_template'::text]))),
    CONSTRAINT ck_business_settings_language_valid CHECK ((language = ANY (ARRAY['ar-EG'::text, 'en'::text]))),
    CONSTRAINT ck_business_settings_tone_valid CHECK ((tone = ANY (ARRAY['friendly'::text, 'formal'::text])))
);


--
-- Name: channel_connections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.channel_connections (
    channel text NOT NULL,
    status text DEFAULT 'disconnected'::text NOT NULL,
    config jsonb NOT NULL,
    secrets_encrypted text,
    last_checked_at timestamp with time zone,
    last_error text,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_channel_connections_channel_valid CHECK ((channel = ANY (ARRAY['whatsapp'::text, 'whatsapp_voice'::text]))),
    CONSTRAINT ck_channel_connections_status_valid CHECK ((status = ANY (ARRAY['connected'::text, 'error'::text, 'disconnected'::text])))
);


--
-- Name: contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.contacts (
    lead_id uuid NOT NULL,
    type text NOT NULL,
    value text NOT NULL,
    source text NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    confidence double precision DEFAULT '0.5'::double precision NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    on_whatsapp boolean,
    CONSTRAINT ck_contacts_source_valid CHECK ((source = ANY (ARRAY['google_places'::text, 'website'::text, 'web_search'::text, 'manual'::text, 'lead_initiated'::text]))),
    CONSTRAINT ck_contacts_type_valid CHECK ((type = ANY (ARRAY['mobile'::text, 'landline'::text, 'email'::text, 'whatsapp_link'::text, 'facebook'::text, 'instagram'::text, 'website'::text])))
);


--
-- Name: conversations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversations (
    lead_id uuid NOT NULL,
    channel text NOT NULL,
    contact_value text DEFAULT ''::text NOT NULL,
    window_expires_at timestamp with time zone,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_conversations_channel_valid CHECK ((channel = ANY (ARRAY['whatsapp'::text, 'whatsapp_voice'::text])))
);


--
-- Name: db_backups; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.db_backups (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_by_user_id uuid,
    status text DEFAULT 'completed'::text NOT NULL,
    size_bytes bigint DEFAULT '0'::bigint NOT NULL,
    server_path text DEFAULT ''::text NOT NULL,
    drive_synced boolean DEFAULT false NOT NULL,
    drive_folder_name text DEFAULT 'NEXUS-Backups'::text NOT NULL,
    issue_note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_db_backups_ck_db_backups_status CHECK ((status = ANY (ARRAY['completed'::text, 'failed'::text, 'issue_flagged'::text])))
);


--
-- Name: demo_routes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.demo_routes (
    test_phone text NOT NULL,
    lead_id uuid NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL
);


--
-- Name: icp_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.icp_versions (
    version integer NOT NULL,
    company_profile jsonb NOT NULL,
    icp jsonb NOT NULL,
    source text NOT NULL,
    is_active boolean DEFAULT false NOT NULL,
    notes text,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_icp_versions_source_valid CHECK ((source = ANY (ARRAY['agent'::text, 'user'::text])))
);


--
-- Name: knowledge_files; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.knowledge_files (
    filename text NOT NULL,
    mime_type text NOT NULL,
    size_bytes bigint NOT NULL,
    storage_path text NOT NULL,
    extracted_text text,
    char_count integer DEFAULT 0 NOT NULL,
    status text DEFAULT 'processing'::text NOT NULL,
    error text,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_knowledge_files_status_valid CHECK ((status = ANY (ARRAY['processing'::text, 'ready'::text, 'failed'::text])))
);


--
-- Name: lead_notes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_notes (
    lead_id uuid NOT NULL,
    author_user_id uuid,
    body text NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL
);


--
-- Name: lead_outcomes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_outcomes (
    lead_id uuid NOT NULL,
    outcome text NOT NULL,
    value_egp numeric(14,2),
    reason text,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_lead_outcomes_outcome_valid CHECK ((outcome = ANY (ARRAY['won'::text, 'lost'::text])))
);


--
-- Name: lead_status_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_status_history (
    lead_id uuid NOT NULL,
    from_status text,
    to_status text NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    actor text NOT NULL,
    actor_user_id uuid,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_lead_status_history_actor_valid CHECK ((actor = ANY (ARRAY['agent'::text, 'user'::text, 'system'::text])))
);


--
-- Name: leads; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.leads (
    source text DEFAULT 'manual'::text NOT NULL,
    source_ref text,
    name text NOT NULL,
    category text,
    address text,
    city text,
    governorate text,
    lat double precision,
    lng double precision,
    website text,
    domain text,
    google_maps_url text,
    rating double precision,
    reviews_count integer,
    raw jsonb DEFAULT '{}'::jsonb NOT NULL,
    status text DEFAULT 'new'::text NOT NULL,
    score integer,
    score_reasons jsonb DEFAULT '[]'::jsonb NOT NULL,
    disqualify_reason text,
    icp_version_id uuid,
    sourcing_run_id uuid,
    sequence_step integer DEFAULT 0 NOT NULL,
    next_action_at timestamp with time zone,
    agent_paused boolean DEFAULT false NOT NULL,
    first_contacted_at timestamp with time zone,
    last_outbound_at timestamp with time zone,
    last_inbound_at timestamp with time zone,
    ref_code text NOT NULL,
    dedupe_key text,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_leads_status_valid CHECK ((status = ANY (ARRAY['new'::text, 'qualified'::text, 'disqualified'::text, 'enriched'::text, 'no_contact'::text, 'queued'::text, 'contacted'::text, 'replied'::text, 'interested'::text, 'not_interested'::text, 'wants_offer'::text, 'wants_management'::text, 'later'::text, 'wrong_contact'::text, 'opted_out'::text, 'won'::text, 'lost'::text])))
);


--
-- Name: learned_insights; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.learned_insights (
    version integer NOT NULL,
    insights jsonb DEFAULT '[]'::jsonb NOT NULL,
    stats jsonb DEFAULT '{}'::jsonb NOT NULL,
    is_active boolean DEFAULT false NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL
);


--
-- Name: llm_provider_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.llm_provider_configs (
    id uuid NOT NULL,
    name character varying(120) NOT NULL,
    provider_type character varying(40) DEFAULT 'custom'::character varying NOT NULL,
    base_url character varying(400) NOT NULL,
    encrypted_api_key text NOT NULL,
    model_smart character varying(200) NOT NULL,
    model_fast character varying(200) NOT NULL,
    reasoning_models character varying(400) DEFAULT ''::character varying NOT NULL,
    priority integer DEFAULT 1 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: message_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.message_templates (
    channel text DEFAULT 'whatsapp'::text NOT NULL,
    name text NOT NULL,
    language text DEFAULT 'ar'::text NOT NULL,
    category text DEFAULT 'MARKETING'::text NOT NULL,
    purpose text,
    body_text text NOT NULL,
    param_count integer DEFAULT 0 NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_message_templates_channel_valid CHECK ((channel = ANY (ARRAY['whatsapp'::text, 'whatsapp_voice'::text]))),
    CONSTRAINT ck_message_templates_purpose_valid CHECK ((purpose = ANY (ARRAY['intro'::text, 'followup'::text]))),
    CONSTRAINT ck_message_templates_status_valid CHECK ((status = ANY (ARRAY['approved'::text, 'pending'::text, 'rejected'::text])))
);


--
-- Name: messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.messages (
    conversation_id uuid,
    lead_id uuid NOT NULL,
    direction text NOT NULL,
    channel text DEFAULT 'whatsapp'::text NOT NULL,
    author text NOT NULL,
    kind text NOT NULL,
    purpose text,
    template_name text,
    template_params jsonb,
    body text DEFAULT ''::text NOT NULL,
    status text NOT NULL,
    provider_message_id text,
    error text,
    sent_at timestamp with time zone,
    approved_by_user_id uuid,
    reply_intent text,
    redirected_to text,
    agent_run_id uuid,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_messages_author_valid CHECK ((author = ANY (ARRAY['agent'::text, 'human'::text, 'lead'::text]))),
    CONSTRAINT ck_messages_channel_valid CHECK ((channel = ANY (ARRAY['whatsapp'::text, 'whatsapp_voice'::text]))),
    CONSTRAINT ck_messages_direction_valid CHECK ((direction = ANY (ARRAY['outbound'::text, 'inbound'::text]))),
    CONSTRAINT ck_messages_kind_valid CHECK ((kind = ANY (ARRAY['template'::text, 'text'::text, 'assisted'::text]))),
    CONSTRAINT ck_messages_purpose_valid CHECK ((purpose = ANY (ARRAY['first_touch'::text, 'followup'::text, 'reply'::text]))),
    CONSTRAINT ck_messages_reply_intent_valid CHECK ((reply_intent = ANY (ARRAY['interested'::text, 'not_interested'::text, 'wants_offer'::text, 'wants_management'::text, 'later'::text, 'wrong_contact'::text, 'opted_out'::text, 'question'::text, 'other'::text]))),
    CONSTRAINT ck_messages_status_valid CHECK ((status = ANY (ARRAY['pending_approval'::text, 'approved'::text, 'rejected'::text, 'awaiting_manual_send'::text, 'queued'::text, 'sent'::text, 'delivered'::text, 'read'::text, 'failed'::text, 'received'::text, 'blocked'::text])))
);


--
-- Name: moderation_actions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.moderation_actions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    actor_user_id uuid NOT NULL,
    actor_role text NOT NULL,
    target_user_id uuid,
    flag_id uuid,
    action text NOT NULL,
    message text DEFAULT ''::text NOT NULL,
    CONSTRAINT ck_moderation_actions_action_valid CHECK ((action = ANY (ARRAY['warn'::text, 'ban'::text, 'unban'::text, 'suspend_tenant'::text, 'unsuspend_tenant'::text, 'dismiss'::text, 'admin_created'::text, 'admin_password_reset'::text, 'admin_disabled'::text, 'admin_enabled'::text])))
);


--
-- Name: notifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notifications (
    lead_id uuid,
    kind text NOT NULL,
    title text NOT NULL,
    body text DEFAULT ''::text NOT NULL,
    read_at timestamp with time zone,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    CONSTRAINT ck_notifications_kind_valid CHECK ((kind = ANY (ARRAY['hot_lead'::text, 'wants_management'::text, 'wants_offer'::text, 'needs_approval'::text, 'channel_error'::text, 'run_failed'::text, 'admin_message'::text, 'support_reply'::text])))
);


--
-- Name: payment_gateways; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payment_gateways (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    provider text NOT NULL,
    display_name text NOT NULL,
    mode text DEFAULT 'sandbox'::text NOT NULL,
    is_authorized boolean DEFAULT false NOT NULL,
    sandbox_account_label text DEFAULT ''::text NOT NULL,
    encrypted_credentials text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_payment_gateways_ck_payment_gateways_mode CHECK ((mode = ANY (ARRAY['sandbox'::text, 'live'::text]))),
    CONSTRAINT ck_payment_gateways_ck_payment_gateways_provider CHECK ((provider = ANY (ARRAY['stripe'::text, 'paypal'::text])))
);


--
-- Name: search_queries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.search_queries (
    run_id uuid,
    source text NOT NULL,
    query_text text NOT NULL,
    region jsonb NOT NULL,
    results_count integer DEFAULT 0 NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL
);


--
-- Name: search_source_configs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.search_source_configs (
    id uuid NOT NULL,
    name character varying(120) NOT NULL,
    source_type character varying(40) DEFAULT 'custom'::character varying NOT NULL,
    base_url character varying(400) DEFAULT ''::character varying NOT NULL,
    encrypted_api_key text DEFAULT ''::text NOT NULL,
    extra_config character varying(400) DEFAULT ''::character varying NOT NULL,
    priority integer DEFAULT 1 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: subscription_plans; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.subscription_plans (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    slug text NOT NULL,
    name text NOT NULL,
    category text DEFAULT 'whatsapp'::text NOT NULL,
    scope text DEFAULT 'per_workspace'::text NOT NULL,
    agent_mode text DEFAULT 'text_only'::text NOT NULL,
    price_usd numeric(10,2) DEFAULT '0'::numeric NOT NULL,
    discount_percent integer DEFAULT 0 NOT NULL,
    contact_sales boolean DEFAULT false NOT NULL,
    description text DEFAULT ''::text NOT NULL,
    features jsonb DEFAULT '[]'::jsonb NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_subscription_plans_ck_subscription_plans_agent_mode CHECK ((agent_mode = ANY (ARRAY['text_only'::text, 'text_voice'::text]))),
    CONSTRAINT ck_subscription_plans_ck_subscription_plans_category CHECK ((category = ANY (ARRAY['whatsapp'::text, 'omnichannel'::text, 'telegram'::text]))),
    CONSTRAINT ck_subscription_plans_ck_subscription_plans_discount CHECK (((discount_percent >= 0) AND (discount_percent <= 90))),
    CONSTRAINT ck_subscription_plans_ck_subscription_plans_scope CHECK ((scope = ANY (ARRAY['per_workspace'::text, 'all_workspaces'::text])))
);


--
-- Name: support_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.support_messages (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    ticket_id uuid NOT NULL,
    author_user_id uuid NOT NULL,
    author_side text NOT NULL,
    body text NOT NULL,
    CONSTRAINT ck_support_messages_author_side_valid CHECK ((author_side = ANY (ARRAY['customer'::text, 'admin'::text])))
);


--
-- Name: support_tickets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.support_tickets (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    number bigint NOT NULL,
    created_by_user_id uuid NOT NULL,
    subject text NOT NULL,
    category text DEFAULT 'other'::text NOT NULL,
    priority text DEFAULT 'normal'::text NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    assigned_admin_id uuid,
    last_message_at timestamp with time zone NOT NULL,
    last_message_by text DEFAULT 'customer'::text NOT NULL,
    customer_read_at timestamp with time zone,
    closed_at timestamp with time zone,
    CONSTRAINT ck_support_tickets_category_valid CHECK ((category = ANY (ARRAY['whatsapp'::text, 'leads'::text, 'agent'::text, 'account'::text, 'bug'::text, 'other'::text]))),
    CONSTRAINT ck_support_tickets_last_message_by_valid CHECK ((last_message_by = ANY (ARRAY['customer'::text, 'admin'::text]))),
    CONSTRAINT ck_support_tickets_priority_valid CHECK ((priority = ANY (ARRAY['low'::text, 'normal'::text, 'high'::text, 'urgent'::text]))),
    CONSTRAINT ck_support_tickets_status_valid CHECK ((status = ANY (ARRAY['open'::text, 'in_progress'::text, 'waiting_customer'::text, 'resolved'::text, 'closed'::text])))
);


--
-- Name: support_tickets_number_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.support_tickets ALTER COLUMN number ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.support_tickets_number_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: tenants; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenants (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    name text NOT NULL,
    suspended_at timestamp with time zone,
    suspended_reason text,
    plan_slug text DEFAULT 'whatsapp-text-workspace'::text NOT NULL
);


--
-- Name: user_devices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_devices (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    device_name text DEFAULT 'Web Browser'::text NOT NULL,
    user_agent text DEFAULT ''::text NOT NULL,
    ip_address text DEFAULT ''::text NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    email text NOT NULL,
    password_hash text NOT NULL,
    full_name text DEFAULT ''::text NOT NULL,
    role text DEFAULT 'owner'::text NOT NULL,
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    tenant_id uuid NOT NULL,
    banned_at timestamp with time zone,
    banned_reason text,
    first_name text DEFAULT ''::text NOT NULL,
    last_name text DEFAULT ''::text NOT NULL,
    phone text DEFAULT ''::text NOT NULL,
    avatar_url text,
    connected_emails jsonb DEFAULT '[]'::jsonb NOT NULL,
    mfa_enabled boolean DEFAULT false NOT NULL,
    last_login_at timestamp with time zone,
    CONSTRAINT ck_users_email_lowercase CHECK ((email = lower(email))),
    CONSTRAINT ck_users_role_valid CHECK ((role = ANY (ARRAY['owner'::text, 'member'::text, 'platform_admin'::text, 'super_admin'::text])))
);


--
-- Name: workspace_memberships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workspace_memberships (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    role text DEFAULT 'owner'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_workspace_memberships_ck_workspace_memberships_role CHECK ((role = ANY (ARRAY['owner'::text, 'member'::text])))
);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: abuse_flags pk_abuse_flags; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.abuse_flags
    ADD CONSTRAINT pk_abuse_flags PRIMARY KEY (id);


--
-- Name: agent_runs pk_agent_runs; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_runs
    ADD CONSTRAINT pk_agent_runs PRIMARY KEY (id);


--
-- Name: agent_steps pk_agent_steps; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_steps
    ADD CONSTRAINT pk_agent_steps PRIMARY KEY (id);


--
-- Name: billing_coupons pk_billing_coupons; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_coupons
    ADD CONSTRAINT pk_billing_coupons PRIMARY KEY (id);


--
-- Name: billing_invoices pk_billing_invoices; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_invoices
    ADD CONSTRAINT pk_billing_invoices PRIMARY KEY (id);


--
-- Name: billing_payment_methods pk_billing_payment_methods; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_payment_methods
    ADD CONSTRAINT pk_billing_payment_methods PRIMARY KEY (id);


--
-- Name: billing_subscriptions pk_billing_subscriptions; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_subscriptions
    ADD CONSTRAINT pk_billing_subscriptions PRIMARY KEY (id);


--
-- Name: business_settings pk_business_settings; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_settings
    ADD CONSTRAINT pk_business_settings PRIMARY KEY (id);


--
-- Name: channel_connections pk_channel_connections; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.channel_connections
    ADD CONSTRAINT pk_channel_connections PRIMARY KEY (id);


--
-- Name: contacts pk_contacts; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT pk_contacts PRIMARY KEY (id);


--
-- Name: conversations pk_conversations; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT pk_conversations PRIMARY KEY (id);


--
-- Name: db_backups pk_db_backups; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.db_backups
    ADD CONSTRAINT pk_db_backups PRIMARY KEY (id);


--
-- Name: demo_routes pk_demo_routes; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.demo_routes
    ADD CONSTRAINT pk_demo_routes PRIMARY KEY (id);


--
-- Name: icp_versions pk_icp_versions; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.icp_versions
    ADD CONSTRAINT pk_icp_versions PRIMARY KEY (id);


--
-- Name: knowledge_files pk_knowledge_files; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_files
    ADD CONSTRAINT pk_knowledge_files PRIMARY KEY (id);


--
-- Name: lead_notes pk_lead_notes; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_notes
    ADD CONSTRAINT pk_lead_notes PRIMARY KEY (id);


--
-- Name: lead_outcomes pk_lead_outcomes; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_outcomes
    ADD CONSTRAINT pk_lead_outcomes PRIMARY KEY (id);


--
-- Name: lead_status_history pk_lead_status_history; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_status_history
    ADD CONSTRAINT pk_lead_status_history PRIMARY KEY (id);


--
-- Name: leads pk_leads; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT pk_leads PRIMARY KEY (id);


--
-- Name: learned_insights pk_learned_insights; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learned_insights
    ADD CONSTRAINT pk_learned_insights PRIMARY KEY (id);


--
-- Name: llm_provider_configs pk_llm_provider_configs; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.llm_provider_configs
    ADD CONSTRAINT pk_llm_provider_configs PRIMARY KEY (id);


--
-- Name: message_templates pk_message_templates; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_templates
    ADD CONSTRAINT pk_message_templates PRIMARY KEY (id);


--
-- Name: messages pk_messages; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT pk_messages PRIMARY KEY (id);


--
-- Name: moderation_actions pk_moderation_actions; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.moderation_actions
    ADD CONSTRAINT pk_moderation_actions PRIMARY KEY (id);


--
-- Name: notifications pk_notifications; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT pk_notifications PRIMARY KEY (id);


--
-- Name: payment_gateways pk_payment_gateways; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_gateways
    ADD CONSTRAINT pk_payment_gateways PRIMARY KEY (id);


--
-- Name: search_queries pk_search_queries; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_queries
    ADD CONSTRAINT pk_search_queries PRIMARY KEY (id);


--
-- Name: search_source_configs pk_search_source_configs; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_source_configs
    ADD CONSTRAINT pk_search_source_configs PRIMARY KEY (id);


--
-- Name: subscription_plans pk_subscription_plans; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subscription_plans
    ADD CONSTRAINT pk_subscription_plans PRIMARY KEY (id);


--
-- Name: support_messages pk_support_messages; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.support_messages
    ADD CONSTRAINT pk_support_messages PRIMARY KEY (id);


--
-- Name: support_tickets pk_support_tickets; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.support_tickets
    ADD CONSTRAINT pk_support_tickets PRIMARY KEY (id);


--
-- Name: tenants pk_tenants; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenants
    ADD CONSTRAINT pk_tenants PRIMARY KEY (id);


--
-- Name: user_devices pk_user_devices; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_devices
    ADD CONSTRAINT pk_user_devices PRIMARY KEY (id);


--
-- Name: users pk_users; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT pk_users PRIMARY KEY (id);


--
-- Name: workspace_memberships pk_workspace_memberships; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_memberships
    ADD CONSTRAINT pk_workspace_memberships PRIMARY KEY (id);


--
-- Name: billing_coupons uq_billing_coupons_code; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_coupons
    ADD CONSTRAINT uq_billing_coupons_code UNIQUE (code);


--
-- Name: billing_invoices uq_billing_invoices_invoice_number; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_invoices
    ADD CONSTRAINT uq_billing_invoices_invoice_number UNIQUE (invoice_number);


--
-- Name: billing_subscriptions uq_billing_subscriptions_tenant_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_subscriptions
    ADD CONSTRAINT uq_billing_subscriptions_tenant_id UNIQUE (tenant_id);


--
-- Name: business_settings uq_business_settings_tenant_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_settings
    ADD CONSTRAINT uq_business_settings_tenant_id UNIQUE (tenant_id);


--
-- Name: channel_connections uq_channel_connections_tenant_id_channel; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.channel_connections
    ADD CONSTRAINT uq_channel_connections_tenant_id_channel UNIQUE (tenant_id, channel);


--
-- Name: contacts uq_contacts_tenant_lead_type_value; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT uq_contacts_tenant_lead_type_value UNIQUE (tenant_id, lead_id, type, value);


--
-- Name: conversations uq_conversations_tenant_lead_channel; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT uq_conversations_tenant_lead_channel UNIQUE (tenant_id, lead_id, channel);


--
-- Name: demo_routes uq_demo_routes_tenant_id_test_phone; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.demo_routes
    ADD CONSTRAINT uq_demo_routes_tenant_id_test_phone UNIQUE (tenant_id, test_phone);


--
-- Name: icp_versions uq_icp_versions_tenant_id_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.icp_versions
    ADD CONSTRAINT uq_icp_versions_tenant_id_version UNIQUE (tenant_id, version);


--
-- Name: leads uq_leads_tenant_id_dedupe_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT uq_leads_tenant_id_dedupe_key UNIQUE (tenant_id, dedupe_key);


--
-- Name: leads uq_leads_tenant_id_ref_code; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT uq_leads_tenant_id_ref_code UNIQUE (tenant_id, ref_code);


--
-- Name: learned_insights uq_learned_insights_tenant_id_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learned_insights
    ADD CONSTRAINT uq_learned_insights_tenant_id_version UNIQUE (tenant_id, version);


--
-- Name: messages uq_messages_provider_message_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT uq_messages_provider_message_id UNIQUE (provider_message_id);


--
-- Name: payment_gateways uq_payment_gateways_provider; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_gateways
    ADD CONSTRAINT uq_payment_gateways_provider UNIQUE (provider);


--
-- Name: subscription_plans uq_subscription_plans_slug; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subscription_plans
    ADD CONSTRAINT uq_subscription_plans_slug UNIQUE (slug);


--
-- Name: support_tickets uq_support_tickets_number; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.support_tickets
    ADD CONSTRAINT uq_support_tickets_number UNIQUE (number);


--
-- Name: users uq_users_email; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT uq_users_email UNIQUE (email);


--
-- Name: workspace_memberships uq_workspace_membership_user_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_memberships
    ADD CONSTRAINT uq_workspace_membership_user_tenant UNIQUE (user_id, tenant_id);


--
-- Name: ix_abuse_flags_status_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_abuse_flags_status_created_at ON public.abuse_flags USING btree (status, created_at);


--
-- Name: ix_abuse_flags_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_abuse_flags_tenant_id ON public.abuse_flags USING btree (tenant_id);


--
-- Name: ix_abuse_flags_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_abuse_flags_user_id ON public.abuse_flags USING btree (user_id);


--
-- Name: ix_agent_runs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_runs_tenant_id ON public.agent_runs USING btree (tenant_id);


--
-- Name: ix_agent_runs_tenant_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_runs_tenant_id_created_at ON public.agent_runs USING btree (tenant_id, created_at);


--
-- Name: ix_agent_steps_run_id_seq; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_steps_run_id_seq ON public.agent_steps USING btree (run_id, seq);


--
-- Name: ix_agent_steps_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_agent_steps_tenant_id ON public.agent_steps USING btree (tenant_id);


--
-- Name: ix_billing_invoices_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_billing_invoices_tenant_id ON public.billing_invoices USING btree (tenant_id);


--
-- Name: ix_billing_payment_methods_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_billing_payment_methods_tenant_id ON public.billing_payment_methods USING btree (tenant_id);


--
-- Name: ix_channel_connections_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_channel_connections_tenant_id ON public.channel_connections USING btree (tenant_id);


--
-- Name: ix_contacts_lead_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_lead_id ON public.contacts USING btree (lead_id);


--
-- Name: ix_contacts_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_tenant_id ON public.contacts USING btree (tenant_id);


--
-- Name: ix_conversations_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_tenant_id ON public.conversations USING btree (tenant_id);


--
-- Name: ix_demo_routes_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_demo_routes_tenant_id ON public.demo_routes USING btree (tenant_id);


--
-- Name: ix_icp_versions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_icp_versions_tenant_id ON public.icp_versions USING btree (tenant_id);


--
-- Name: ix_knowledge_files_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_files_tenant_id ON public.knowledge_files USING btree (tenant_id);


--
-- Name: ix_knowledge_files_tenant_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_knowledge_files_tenant_id_created_at ON public.knowledge_files USING btree (tenant_id, created_at);


--
-- Name: ix_lead_notes_lead_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_notes_lead_id ON public.lead_notes USING btree (lead_id);


--
-- Name: ix_lead_notes_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_notes_tenant_id ON public.lead_notes USING btree (tenant_id);


--
-- Name: ix_lead_outcomes_lead_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_outcomes_lead_id ON public.lead_outcomes USING btree (lead_id);


--
-- Name: ix_lead_outcomes_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_outcomes_tenant_id ON public.lead_outcomes USING btree (tenant_id);


--
-- Name: ix_lead_outcomes_tenant_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_outcomes_tenant_id_created_at ON public.lead_outcomes USING btree (tenant_id, created_at);


--
-- Name: ix_lead_status_history_lead_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_status_history_lead_id ON public.lead_status_history USING btree (lead_id);


--
-- Name: ix_lead_status_history_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_status_history_tenant_id ON public.lead_status_history USING btree (tenant_id);


--
-- Name: ix_leads_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_tenant_id ON public.leads USING btree (tenant_id);


--
-- Name: ix_leads_tenant_id_next_action_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_tenant_id_next_action_at ON public.leads USING btree (tenant_id, next_action_at);


--
-- Name: ix_leads_tenant_id_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_tenant_id_status ON public.leads USING btree (tenant_id, status);


--
-- Name: ix_learned_insights_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_learned_insights_tenant_id ON public.learned_insights USING btree (tenant_id);


--
-- Name: ix_message_templates_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_templates_tenant_id ON public.message_templates USING btree (tenant_id);


--
-- Name: ix_messages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_tenant_id ON public.messages USING btree (tenant_id);


--
-- Name: ix_messages_tenant_id_lead_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_tenant_id_lead_id_created_at ON public.messages USING btree (tenant_id, lead_id, created_at);


--
-- Name: ix_messages_tenant_id_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_tenant_id_status ON public.messages USING btree (tenant_id, status);


--
-- Name: ix_moderation_actions_target_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_moderation_actions_target_user_id ON public.moderation_actions USING btree (target_user_id);


--
-- Name: ix_moderation_actions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_moderation_actions_tenant_id ON public.moderation_actions USING btree (tenant_id);


--
-- Name: ix_notifications_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_tenant_id ON public.notifications USING btree (tenant_id);


--
-- Name: ix_notifications_tenant_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_tenant_id_created_at ON public.notifications USING btree (tenant_id, created_at);


--
-- Name: ix_search_queries_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_queries_tenant_id ON public.search_queries USING btree (tenant_id);


--
-- Name: ix_search_queries_tenant_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_search_queries_tenant_id_created_at ON public.search_queries USING btree (tenant_id, created_at);


--
-- Name: ix_support_messages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_support_messages_tenant_id ON public.support_messages USING btree (tenant_id);


--
-- Name: ix_support_messages_ticket_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_support_messages_ticket_id ON public.support_messages USING btree (ticket_id);


--
-- Name: ix_support_tickets_status_last_message_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_support_tickets_status_last_message_at ON public.support_tickets USING btree (status, last_message_at);


--
-- Name: ix_support_tickets_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_support_tickets_tenant_id ON public.support_tickets USING btree (tenant_id);


--
-- Name: ix_user_devices_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_devices_user_id ON public.user_devices USING btree (user_id);


--
-- Name: ix_users_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_users_tenant_id ON public.users USING btree (tenant_id);


--
-- Name: ix_workspace_memberships_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workspace_memberships_tenant_id ON public.workspace_memberships USING btree (tenant_id);


--
-- Name: ix_workspace_memberships_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workspace_memberships_user_id ON public.workspace_memberships USING btree (user_id);


--
-- Name: uq_icp_versions_one_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_icp_versions_one_active ON public.icp_versions USING btree (tenant_id) WHERE is_active;


--
-- Name: uq_learned_insights_one_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_learned_insights_one_active ON public.learned_insights USING btree (tenant_id) WHERE is_active;


--
-- Name: abuse_flags fk_abuse_flags_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.abuse_flags
    ADD CONSTRAINT fk_abuse_flags_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_runs fk_agent_runs_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_runs
    ADD CONSTRAINT fk_agent_runs_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: agent_steps fk_agent_steps_run_id_agent_runs; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_steps
    ADD CONSTRAINT fk_agent_steps_run_id_agent_runs FOREIGN KEY (run_id) REFERENCES public.agent_runs(id) ON DELETE CASCADE;


--
-- Name: agent_steps fk_agent_steps_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.agent_steps
    ADD CONSTRAINT fk_agent_steps_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: billing_invoices fk_billing_invoices_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_invoices
    ADD CONSTRAINT fk_billing_invoices_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: billing_payment_methods fk_billing_payment_methods_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_payment_methods
    ADD CONSTRAINT fk_billing_payment_methods_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: billing_subscriptions fk_billing_subscriptions_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.billing_subscriptions
    ADD CONSTRAINT fk_billing_subscriptions_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: business_settings fk_business_settings_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.business_settings
    ADD CONSTRAINT fk_business_settings_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: channel_connections fk_channel_connections_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.channel_connections
    ADD CONSTRAINT fk_channel_connections_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: contacts fk_contacts_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT fk_contacts_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: contacts fk_contacts_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT fk_contacts_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: conversations fk_conversations_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT fk_conversations_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: conversations fk_conversations_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT fk_conversations_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: demo_routes fk_demo_routes_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.demo_routes
    ADD CONSTRAINT fk_demo_routes_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: demo_routes fk_demo_routes_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.demo_routes
    ADD CONSTRAINT fk_demo_routes_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: icp_versions fk_icp_versions_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.icp_versions
    ADD CONSTRAINT fk_icp_versions_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: knowledge_files fk_knowledge_files_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.knowledge_files
    ADD CONSTRAINT fk_knowledge_files_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: lead_notes fk_lead_notes_author_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_notes
    ADD CONSTRAINT fk_lead_notes_author_user_id_users FOREIGN KEY (author_user_id) REFERENCES public.users(id) ON DELETE SET NULL;


--
-- Name: lead_notes fk_lead_notes_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_notes
    ADD CONSTRAINT fk_lead_notes_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: lead_notes fk_lead_notes_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_notes
    ADD CONSTRAINT fk_lead_notes_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: lead_outcomes fk_lead_outcomes_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_outcomes
    ADD CONSTRAINT fk_lead_outcomes_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: lead_outcomes fk_lead_outcomes_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_outcomes
    ADD CONSTRAINT fk_lead_outcomes_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: lead_status_history fk_lead_status_history_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_status_history
    ADD CONSTRAINT fk_lead_status_history_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: lead_status_history fk_lead_status_history_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_status_history
    ADD CONSTRAINT fk_lead_status_history_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: leads fk_leads_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT fk_leads_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: learned_insights fk_learned_insights_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.learned_insights
    ADD CONSTRAINT fk_learned_insights_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: message_templates fk_message_templates_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_templates
    ADD CONSTRAINT fk_message_templates_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: messages fk_messages_agent_run_id_agent_runs; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT fk_messages_agent_run_id_agent_runs FOREIGN KEY (agent_run_id) REFERENCES public.agent_runs(id) ON DELETE SET NULL;


--
-- Name: messages fk_messages_conversation_id_conversations; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT fk_messages_conversation_id_conversations FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE SET NULL;


--
-- Name: messages fk_messages_lead_id_leads; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT fk_messages_lead_id_leads FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;


--
-- Name: messages fk_messages_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT fk_messages_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: moderation_actions fk_moderation_actions_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.moderation_actions
    ADD CONSTRAINT fk_moderation_actions_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: notifications fk_notifications_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notifications_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: search_queries fk_search_queries_run_id_agent_runs; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_queries
    ADD CONSTRAINT fk_search_queries_run_id_agent_runs FOREIGN KEY (run_id) REFERENCES public.agent_runs(id) ON DELETE SET NULL;


--
-- Name: search_queries fk_search_queries_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.search_queries
    ADD CONSTRAINT fk_search_queries_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: support_messages fk_support_messages_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.support_messages
    ADD CONSTRAINT fk_support_messages_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: support_messages fk_support_messages_ticket_id_support_tickets; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.support_messages
    ADD CONSTRAINT fk_support_messages_ticket_id_support_tickets FOREIGN KEY (ticket_id) REFERENCES public.support_tickets(id) ON DELETE CASCADE;


--
-- Name: support_tickets fk_support_tickets_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.support_tickets
    ADD CONSTRAINT fk_support_tickets_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: user_devices fk_user_devices_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_devices
    ADD CONSTRAINT fk_user_devices_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: users fk_users_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT fk_users_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: workspace_memberships fk_workspace_memberships_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_memberships
    ADD CONSTRAINT fk_workspace_memberships_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;


--
-- Name: workspace_memberships fk_workspace_memberships_user_id_users; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_memberships
    ADD CONSTRAINT fk_workspace_memberships_user_id_users FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--

\unrestrict dAUiKy5hR9J6hofonb7qfRhQv8K9wvuefWmtsJFRnXoROcFNlU4TnnNLgwGSb87

