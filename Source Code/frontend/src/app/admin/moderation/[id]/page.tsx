"use client";

import { useParams } from "next/navigation";
import { ModerationFlagDetail } from "@/features/admin/components/moderation-flag-detail";

export default function AdminModerationFlagPage() {
  const { id } = useParams<{ id: string }>();
  return <ModerationFlagDetail flagId={id} />;
}
