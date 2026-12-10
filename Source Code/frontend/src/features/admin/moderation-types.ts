// Shapes of /api/v1/admin/moderation (backend/app/api/admin_moderation.py, CONTRACTS section 11).

export type FlagStatus = "open" | "dismissed" | "actioned";
export type FlagSeverity = "low" | "medium" | "high";
export type FlagSource = "lead_create" | "simulated_reply" | "support_chat";
export type FlagCategory = "prompt_injection" | "price_manipulation" | "malicious_link" | "deception";

export interface ModerationPerson {
  id: string;
  email: string;
  full_name: string;
  role: string;
  banned_at: string | null;
  banned_reason: string | null;
}

export interface ModerationWorkspace {
  id: string;
  name: string;
  suspended_at: string | null;
  suspended_reason: string | null;
}

export interface AbuseFlag {
  id: string;
  created_at: string;
  source: FlagSource;
  categories: FlagCategory[];
  severity: FlagSeverity;
  status: FlagStatus;
  excerpt: string;
  details: { matches?: { field: string; category: FlagCategory; match: string }[]; backfilled?: boolean };
  lead_id: string | null;
  lead_name: string | null;
  reviewed_at: string | null;
  user: ModerationPerson | null;
  workspace: ModerationWorkspace;
}

export interface ModerationAction {
  id: string;
  created_at: string;
  action:
    | "warn"
    | "ban"
    | "unban"
    | "suspend_tenant"
    | "unsuspend_tenant"
    | "dismiss"
    | "admin_created"
    | "admin_password_reset"
    | "admin_disabled"
    | "admin_enabled";
  message: string;
  actor_email: string | null;
  actor_role: string;
  target_user_id: string | null;
  target_email: string | null;
  workspace_id: string;
  workspace_name: string | null;
  flag_id: string | null;
}

export interface AbuseFlagDetail extends AbuseFlag {
  user_flag_count: number;
  other_flags: AbuseFlag[];
  history: ModerationAction[];
}

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface ModerationSummary {
  open_flags: number;
  open_high: number;
  banned_users: number;
  suspended_workspaces: number;
}

export const CATEGORY_LABELS: Record<FlagCategory, string> = {
  prompt_injection: "Prompt injection",
  deception: "Asked the AI to lie",
  price_manipulation: "Fake discount / free",
  malicious_link: "Suspicious link",
};

export const SOURCE_LABELS: Record<FlagSource, string> = {
  lead_create: "Added a lead",
  simulated_reply: "Simulated a customer reply",
  support_chat: "AI support chat",
};

export const ACTION_LABELS: Record<ModerationAction["action"], string> = {
  warn: "Warning sent",
  ban: "User banned",
  unban: "Ban lifted",
  suspend_tenant: "Workspace suspended",
  unsuspend_tenant: "Workspace restored",
  dismiss: "Flag dismissed",
  admin_created: "Admin added",
  admin_password_reset: "Admin password reset",
  admin_disabled: "Admin disabled",
  admin_enabled: "Admin re-enabled",
};

export const SEVERITY_STYLES: Record<FlagSeverity, string> = {
  high: "border-destructive/30 bg-destructive/10 text-destructive",
  medium: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  low: "border-border bg-muted text-muted-foreground",
};

export const DEFAULT_WARNING =
  "Our system detected an attempt to make the NEXUS AI assistant ignore its rules or mislead your customers " +
  "(for example: hidden instructions, fake discounts, or asking it to pretend to be human). " +
  "This is against the NEXUS terms of use. Please stop; repeated attempts will lead to your account being suspended.\n\n" +
  "رصدنا محاولة لجعل مساعد NEXUS يتجاهل قواعده أو يضلل عملاءك. ده مخالف لشروط الاستخدام، " +
  "ولو اتكررت هيتم إيقاف الحساب.";

export function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
