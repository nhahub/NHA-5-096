import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import {
  PRIORITY_STYLES,
  STATUS_STYLES,
  formatWhen,
  type TicketPriority,
  type TicketStatus,
} from "@/features/support/support-types";
import { cn } from "@/lib/utils";

export function TicketStatusBadge({ status, labels }: { status: TicketStatus; labels: Record<TicketStatus, string> }) {
  return (
    <Badge variant="outline" className={cn("whitespace-nowrap", STATUS_STYLES[status])}>
      {labels[status]}
    </Badge>
  );
}

export function TicketPriorityBadge({ priority }: { priority: TicketPriority }) {
  if (priority === "normal") return null;
  return (
    <Badge variant="outline" className={cn("capitalize", PRIORITY_STYLES[priority])}>
      {priority}
    </Badge>
  );
}

export interface ThreadMessage {
  id: string;
  createdAt: string;
  author: string;
  detail?: string | null; // e.g. the admin's email, shown to admins only
  body: string;
  ownSide: boolean; // drawn on the right
  fromTeam: boolean; // written by the NEXUS team
}

function cleanLatex(text: string): string {
  return text
    .replace(/\$\$([\s\S]*?)\$\$/g, "$1")
    .replace(/\\\[([\s\S]*?)\\\]/g, "$1")
    .replace(/\\\(([\s\S]*?)\\\)/g, "$1")
    .replace(/\$([^$\n]+?)\$/g, "$1");
}

function renderInlineFormatting(text: string): ReactNode[] {
  const cleaned = cleanLatex(text);
  const parts = cleaned.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="rounded bg-muted px-1 py-0.5 font-mono text-[12px]">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return (
        <em key={idx} className="italic">
          {part.slice(1, -1)}
        </em>
      );
    }
    return part;
  });
}

export function FormattedMessage({ text }: { text: string }) {
  const normalized = text.trim();
  const isTranscript =
    normalized.includes("--- AI Support Transcript ---") ||
    (/^(Customer|AI Assistant):/m.test(normalized) && /\n\s*(Customer|AI Assistant):/m.test(normalized));

  if (isTranscript) {
    const body = normalized.replace(/^---\s*AI Support Transcript\s*---\s*/i, "");
    const turns = body
      .split(/\n{2,}(?=(?:Customer|AI Assistant):)/)
      .map((block) => block.trim())
      .filter(Boolean);

    return (
      <div className="space-y-2.5">
        <p className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
          AI Pre-Ticket Conversation
        </p>
        <div className="space-y-2">
          {turns.map((turn, idx) => {
            const isAi = turn.startsWith("AI Assistant:");
            const label = isAi ? "AI Assistant" : turn.startsWith("Customer:") ? "Customer" : null;
            const content = label ? turn.slice(label.length + 1).trim() : turn;
            return (
              <div
                key={idx}
                className={cn(
                  "rounded-xl border px-3 py-2 text-xs leading-relaxed",
                  isAi
                    ? "border-border/70 bg-surface/60 text-foreground"
                    : "border-primary/25 bg-primary/8 text-foreground",
                )}
              >
                {label && (
                  <span
                    className={cn(
                      "mb-1 inline-block text-[10px] font-bold uppercase",
                      isAi ? "text-muted-foreground" : "text-primary",
                    )}
                  >
                    {label}
                  </span>
                )}
                <p dir="auto" className="whitespace-pre-wrap break-words">
                  {renderInlineFormatting(content)}
                </p>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div dir="auto" className="space-y-1.5 whitespace-pre-wrap break-words text-sm leading-relaxed">
      {normalized.split("\n").map((line, idx) => (
        <p key={idx}>{renderInlineFormatting(line)}</p>
      ))}
    </div>
  );
}

/** A ticket conversation, oldest first. Bodies are rendered safely via FormattedMessage. */
export function TicketThread({ messages }: { messages: ThreadMessage[] }) {
  return (
    <ol className="space-y-3" aria-label="Conversation">
      {messages.map((m) => (
        <li key={m.id} className={cn("flex", m.ownSide ? "justify-end" : "justify-start")}>
          <div
            className={cn(
              "max-w-[85%] rounded-2xl border px-4 py-3",
              m.fromTeam ? "border-primary/25 bg-primary/5" : "border-border bg-card",
            )}
          >
            <p className="mb-1.5 flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
              <span dir="auto" className="font-semibold text-foreground">
                {m.author}
              </span>
              {m.detail && <span>{m.detail}</span>}
              <time dateTime={m.createdAt}>{formatWhen(m.createdAt)}</time>
            </p>
            <div className="text-foreground">
              <FormattedMessage text={m.body} />
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
