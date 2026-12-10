"use client";

import { useParams } from "next/navigation";
import { SupportTicketView } from "@/features/support/components/support-ticket-view";

export default function SupportTicketPage() {
  const { id } = useParams<{ id: string }>();
  return <SupportTicketView id={id} />;
}
