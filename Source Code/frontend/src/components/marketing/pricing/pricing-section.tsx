"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Check, MessageSquare, Mic, PhoneCall } from "lucide-react";
import { SectionContainer } from "@/components/shared/section-container";
import { SectionHeading } from "@/components/shared/section-heading";
import { AuroraText } from "@/components/ui/aurora-text";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { BorderBeam } from "@/components/ui/border-beam";
import { PLANS, fromApiPlan, type ApiPlanOut, type Plan } from "@/config/plans";
import { siteConfig } from "@/config/site";
import { MotionReveal } from "@/lib/libraries/motion";

export function PricingSection() {
  const [plans, setPlans] = useState<readonly Plan[]>(PLANS);

  useEffect(() => {
    fetch("/api/v1/plans?category=whatsapp")
      .then((r) => (r.ok ? r.json() : null))
      .then((rows: ApiPlanOut[] | null) => {
        if (Array.isArray(rows) && rows.length > 0) {
          setPlans(rows.map(fromApiPlan));
        }
      })
      .catch(() => {});
  }, []);

  return (
    <SectionContainer id="pricing" className="bg-background">
      <SectionHeading
        title={
          <>
            Choose the right WhatsApp plan for your{" "}
            <AuroraText colors={["#079669", "#65A30D", "#84CC16", "#10B981"]} speed={1.2} className="font-extrabold">
              growth.
            </AuroraText>
          </>
        }
        description="WhatsApp AI plans — choose Per Workspace or All Workspaces, with Text Only or Text & Voice Agent."
      />

      <div className="mt-6 flex justify-center">
        <Badge className="bg-primary/15 px-3 py-1 text-xs font-semibold text-primary dark:text-lime-300">
          Channel Category: WhatsApp
        </Badge>
      </div>

      <div className="mt-10 grid gap-6 md:grid-cols-2">
        {plans.map((plan, idx) => {
          const hasDiscount = plan.discountPercent > 0 && !plan.custom;
          return (
            <MotionReveal key={plan.id} delay={idx * 0.06}>
              <Card
                className={`relative flex h-full flex-col justify-between overflow-hidden rounded-2xl bg-card ${
                  plan.recommended
                    ? "border-transparent shadow-lg shadow-emerald-950/10"
                    : "border-border shadow-xs"
                }`}
              >
                {plan.recommended && (
                  <BorderBeam
                    duration={6}
                    size={400}
                    reverse
                    borderWidth={2}
                    colorFrom="#10B981"
                    colorTo="#84CC16"
                  />
                )}
                <CardHeader>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="outline" className="text-[11px]">
                        {plan.scope === "per_workspace" ? "Per Workspace" : "All Workspaces"}
                      </Badge>
                      <Badge variant="secondary" className="gap-1 text-[11px]">
                        {plan.agentMode === "text_voice" ? (
                          <>
                            <Mic className="size-3" /> Text &amp; Voice
                          </>
                        ) : (
                          <>
                            <MessageSquare className="size-3" /> Text Only
                          </>
                        )}
                      </Badge>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {hasDiscount && (
                        <Badge className="bg-amber-500/20 text-[11px] font-bold text-amber-800 dark:text-amber-200">
                          {plan.discountPercent}% OFF
                        </Badge>
                      )}
                      {plan.recommended && (
                        <Badge className="border-0 bg-gradient-to-r from-[#10B981] to-[#84CC16] font-bold text-[#032219]">
                          Popular
                        </Badge>
                      )}
                    </div>
                  </div>
                  <CardTitle className="mt-2 text-lg font-bold text-foreground">{plan.name}</CardTitle>
                  {plan.custom ? (
                    <p className="mt-2 flex items-center gap-1.5 text-xl font-extrabold text-primary">
                      <PhoneCall className="size-4" />
                      Custom Offer (Contact NEXUS)
                    </p>
                  ) : (
                    <div className="mt-2 flex items-baseline gap-2">
                      <span className="text-3xl font-extrabold text-foreground">
                        ${plan.effectiveMonthlyUsd}
                      </span>
                      {hasDiscount && (
                        <span className="text-sm text-muted-foreground line-through">
                          ${plan.baseMonthlyUsd}
                        </span>
                      )}
                      <span className="text-sm font-medium text-muted-foreground">/ month / workspace</span>
                    </div>
                  )}
                  <p className="mt-1 text-sm text-muted-foreground">{plan.description}</p>
                </CardHeader>

                <CardContent className="space-y-2.5">
                  {plan.features.map((feat) => (
                    <div key={feat} className="flex items-start gap-2.5 text-sm text-foreground">
                      <Check className="mt-0.5 size-4 shrink-0 text-primary" />
                      <span>{feat}</span>
                    </div>
                  ))}
                </CardContent>

                <CardFooter>
                  {plan.custom ? (
                    <Button
                      variant="outline"
                      className="w-full rounded-full font-bold"
                      render={<Link href={siteConfig.links.register}>Contact NEXUS Team</Link>}
                    />
                  ) : (
                    <Button
                      className={`w-full rounded-full font-bold ${
                        plan.recommended
                          ? "bg-gradient-to-r from-[#10B981] to-[#84CC16] text-[#032219] transition-opacity hover:opacity-90"
                          : "bg-surface text-foreground hover:bg-surface-secondary"
                      }`}
                      render={<Link href={siteConfig.links.register}>Start Free Trial</Link>}
                    />
                  )}
                </CardFooter>
              </Card>
            </MotionReveal>
          );
        })}
      </div>
    </SectionContainer>
  );
}
