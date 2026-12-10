// Shapes of /api/v1/support and /api/v1/admin/support (backend/app/api/support.py, admin_support.py;
// CONTRACTS section 11, support).

export type TicketCategory = "whatsapp" | "leads" | "agent" | "account" | "bug" | "other";
export type TicketPriority = "low" | "normal" | "high" | "urgent";
export type TicketStatus = "open" | "in_progress" | "waiting_customer" | "resolved" | "closed";

export interface Ticket {
  id: string;
  number: number;
  subject: string;
  category: TicketCategory;
  priority: TicketPriority;
  status: TicketStatus;
  created_at: string;
  last_message_at: string;
  last_message_by: "customer" | "admin";
  closed_at: string | null;
  has_new_reply: boolean;
  message_count: number;
}

export interface TicketMessage {
  id: string;
  created_at: string;
  author_side: "customer" | "admin";
  author_name: string;
  is_you: boolean;
  body: string;
}

export interface TicketDetail extends Ticket {
  messages: TicketMessage[];
}

export interface TicketPage<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface SupportPerson {
  id: string;
  email: string;
  full_name: string;
  banned_at: string | null;
}

export interface AdminTicket extends Omit<Ticket, "has_new_reply"> {
  needs_reply: boolean;
  workspace: { id: string; name: string; company_name: string | null; suspended_at: string | null };
  requester: SupportPerson | null;
  assignee: SupportPerson | null;
}

export interface AdminTicketMessage {
  id: string;
  created_at: string;
  author_side: "customer" | "admin";
  author_name: string;
  author_email: string | null;
  body: string;
}

export interface AdminTicketDetail extends AdminTicket {
  messages: AdminTicketMessage[];
  recent_tickets: AdminTicket[];
}

export interface AdminTicketList extends TicketPage<AdminTicket> {
  counts: { active: number; needs_reply: number; urgent: number; mine: number };
}

export const CATEGORY_LABELS: Record<TicketCategory, string> = {
  whatsapp: "WhatsApp",
  leads: "Leads",
  agent: "AI agent",
  account: "Account & login",
  bug: "Something is broken",
  other: "Other",
};

export const STATUS_LABELS: Record<TicketStatus, string> = {
  open: "Open",
  in_progress: "In progress",
  waiting_customer: "Waiting for you",
  resolved: "Resolved",
  closed: "Closed",
};

// Admins read "waiting_customer" from the other side.
export const ADMIN_STATUS_LABELS: Record<TicketStatus, string> = {
  ...STATUS_LABELS,
  waiting_customer: "Waiting on customer",
};

export const STATUS_STYLES: Record<TicketStatus, string> = {
  open: "border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300",
  in_progress: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  waiting_customer: "border-violet-500/30 bg-violet-500/10 text-violet-700 dark:text-violet-300",
  resolved: "border-primary/30 bg-primary/10 text-primary",
  closed: "border-border bg-muted text-muted-foreground",
};

export const PRIORITY_STYLES: Record<TicketPriority, string> = {
  low: "text-muted-foreground",
  normal: "text-muted-foreground",
  high: "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  urgent: "border-destructive/30 bg-destructive/10 text-destructive",
};

export const DONE_STATUSES: TicketStatus[] = ["resolved", "closed"];

export const TEXTAREA =
  "w-full rounded-lg border border-input bg-surface/70 px-3 py-2 text-sm dark:border-[#223D27] dark:bg-[#0A140C]";
export const SELECT = "h-9 rounded-lg border border-input bg-surface/70 px-2 text-sm";

export function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function formatAgo(iso: string): string {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}
