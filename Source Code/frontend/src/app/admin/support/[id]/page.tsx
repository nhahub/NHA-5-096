"use client";

import { useParams } from "next/navigation";
import { SupportTicketAdmin } from "@/features/admin/components/support-ticket-admin";

export default function AdminSupportTicketDetailsPage() {
  const { id } = useParams<{ id: string }>();
  return <SupportTicketAdmin id={id} />;
}
