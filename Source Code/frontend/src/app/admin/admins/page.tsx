import { RouteGuard } from "@/components/auth/route-guard";
import { AdminManagement } from "@/features/admin/components/admin-management";

export default function AdminAdminsPage() {
  return (
    <RouteGuard allowedRoles={["super_admin"]}>
      <AdminManagement />
    </RouteGuard>
  );
}
