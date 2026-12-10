// The subscription plans, shared by the public pricing section and the in-app billing page.
// Live prices and discounts are managed by Super Admin in /admin/plans (/api/v1/plans).

export type PlanId =
  | "whatsapp-text-workspace"
  | "whatsapp-voice-workspace"
  | "whatsapp-text-all"
  | "whatsapp-voice-all";

export type PlanScope = "per_workspace" | "all_workspaces";
export type PlanAgentMode = "text_only" | "text_voice";

export interface Plan {
  id: PlanId;
  slug: string;
  name: string;
  category: "whatsapp";
  scope: PlanScope;
  agentMode: PlanAgentMode;
  baseMonthlyUsd: number;
  discountPercent: number;
  effectiveMonthlyUsd: number;
  description: string;
  features: readonly string[];
  recommended: boolean;
  custom: boolean;
}

export interface ApiPlanOut {
  id: string;
  slug: string;
  name: string;
  category: string;
  scope: PlanScope;
  agent_mode: PlanAgentMode;
  price_usd: string | number;
  discount_percent: number;
  effective_price_usd: string | number;
  contact_sales: boolean;
  description: string;
  features: string[];
  is_active: boolean;
  sort_order: number;
}

export function fromApiPlan(p: ApiPlanOut): Plan {
  return {
    id: p.slug as PlanId,
    slug: p.slug,
    name: p.name,
    category: "whatsapp",
    scope: p.scope,
    agentMode: p.agent_mode,
    baseMonthlyUsd: Number(p.price_usd),
    discountPercent: p.discount_percent,
    effectiveMonthlyUsd: Number(p.effective_price_usd),
    description: p.description,
    features: p.features,
    recommended: p.slug === "whatsapp-voice-workspace",
    custom: p.contact_sales,
  };
}

export const PLANS: readonly Plan[] = [
  {
    id: "whatsapp-text-workspace",
    slug: "whatsapp-text-workspace",
    name: "WhatsApp Text Agent",
    category: "whatsapp",
    scope: "per_workspace",
    agentMode: "text_only",
    baseMonthlyUsd: 49,
    discountPercent: 0,
    effectiveMonthlyUsd: 49,
    description: "AI-powered WhatsApp text outreach, lead qualification, and reply automation for a single workspace.",
    features: [
      "Single business workspace",
      "AI Text Outreach & Reply Agent",
      "Lead discovery & phone enrichment",
      "Built-in CRM pipeline & analytics",
    ],
    recommended: false,
    custom: false,
  },
  {
    id: "whatsapp-voice-workspace",
    slug: "whatsapp-voice-workspace",
    name: "WhatsApp Text & Voice Agent",
    category: "whatsapp",
    scope: "per_workspace",
    agentMode: "text_voice",
    baseMonthlyUsd: 89,
    discountPercent: 0,
    effectiveMonthlyUsd: 89,
    description: "Full WhatsApp text automation plus AI voice agent capabilities for a single workspace.",
    features: [
      "Single business workspace",
      "Everything in Text Agent",
      "AI Voice Note & Call Agent",
      "Priority hot-lead alerts",
    ],
    recommended: true,
    custom: false,
  },
  {
    id: "whatsapp-text-all",
    slug: "whatsapp-text-all",
    name: "WhatsApp Text Agent (All Workspaces)",
    category: "whatsapp",
    scope: "all_workspaces",
    agentMode: "text_only",
    baseMonthlyUsd: 0,
    discountPercent: 0,
    effectiveMonthlyUsd: 0,
    description: "Multi-workspace WhatsApp text automation for business owners managing multiple teams. Custom offer by NEXUS.",
    features: [
      "Unlimited business workspaces",
      "AI Text Outreach & Reply Agent",
      "Dedicated team onboarding",
      "Custom volume pricing via NEXUS call",
    ],
    recommended: false,
    custom: true,
  },
  {
    id: "whatsapp-voice-all",
    slug: "whatsapp-voice-all",
    name: "WhatsApp Text & Voice Agent (All Workspaces)",
    category: "whatsapp",
    scope: "all_workspaces",
    agentMode: "text_voice",
    baseMonthlyUsd: 0,
    discountPercent: 0,
    effectiveMonthlyUsd: 0,
    description: "Multi-workspace WhatsApp text & voice AI suite across all your businesses. Custom offer by NEXUS.",
    features: [
      "Unlimited business workspaces",
      "Everything in Text & Voice Agent",
      "Cross-workspace reporting & SLA",
      "Custom enterprise pricing via NEXUS call",
    ],
    recommended: false,
    custom: true,
  },
];
