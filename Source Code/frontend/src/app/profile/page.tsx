"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AdminShell } from "@/components/layout/admin-shell";
import { CustomerShell } from "@/components/layout/customer-shell";
import { AUTH_ROUTES, isAdminRole } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { ProfilePageContent } from "@/features/profile/components/profile-page";

export default function ProfileRoutePage() {
  const { user, isAuthenticated, isLoading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.replace(`${AUTH_ROUTES.login}?next=/profile`);
    }
  }, [isLoading, isAuthenticated, router]);

  if (isLoading || !isAuthenticated || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        Loading profile...
      </div>
    );
  }

  if (isAdminRole(user.role)) {
    return (
      <AdminShell>
        <ProfilePageContent />
      </AdminShell>
    );
  }

  return (
    <CustomerShell>
      <ProfilePageContent />
    </CustomerShell>
  );
}
