"use client";

import { useParams } from "next/navigation";
import { CustomerDetail } from "@/features/admin/components/customer-detail";

export default function AdminCustomerDetailsPage() {
  const { id } = useParams<{ id: string }>();
  return <CustomerDetail id={id} />;
}
