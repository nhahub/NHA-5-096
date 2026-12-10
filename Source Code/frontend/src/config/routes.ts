import type { UserRole } from "@/lib/mock-api/types";

export const AUTH_ROUTES = {
  login: "/login",
  register: "/register",
  signup: "/signup",
} as const;

export const PROFILE_ROUTE = "/profile" as const;
export const DEVICES_ROUTE = "/devices" as const;
export const WORKSPACES_ROUTE = "/workspaces" as const;

export const CUSTOMER_ROUTES = {
  dashboard: "/dashboard",
  team: "/team",
  onboarding: "/onboarding",
  icp: "/icp",
  leads: "/leads",
  leadDetail: (id: string) => `/leads/${id}`,
  pipeline: "/pipeline",
  outreach: "/outreach",
  reports: "/reports",
  support: "/support",
  supportDetail: (id: string) => `/support/${id}`,
  settings: "/settings",
} as const;

export const ADMIN_ROUTES = {
  dashboard: "/admin",
  customers: "/admin/customers",
  customerDetail: (id: string) => `/admin/customers/${id}`,
  admins: "/admin/admins",
  activity: "/admin/activity",
  activityDetail: (id: string) => `/admin/activity/${id}`,
  plans: "/admin/plans",
  billing: "/admin/billing",
  llmProviders: "/admin/llm-providers",
  searchSources: "/admin/search-sources",
  support: "/admin/support",
  supportDetail: (id: string) => `/admin/support/${id}`,
  security: "/admin/security",
  moderation: "/admin/moderation",
  moderationDetail: (id: string) => `/admin/moderation/${id}`,
} as const;

export const CUSTOMER_ROLES: UserRole[] = ["tenant_owner", "tenant_member"];
export const ADMIN_ROLES: UserRole[] = ["super_admin", "platform_admin"];

export function isAdminRole(role: UserRole): boolean {
  return role === "super_admin" || role === "platform_admin";
}

export function isCustomerRole(role: UserRole): boolean {
  return role === "tenant_owner" || role === "tenant_member";
}

export function getDefaultRouteForRole(role: UserRole): string {
  return isAdminRole(role) ? ADMIN_ROUTES.dashboard : CUSTOMER_ROUTES.dashboard;
}

export function canAccessRoute(role: UserRole, pathname: string): boolean {
  if (
    pathname === PROFILE_ROUTE ||
    pathname.startsWith(`${PROFILE_ROUTE}/`) ||
    pathname === DEVICES_ROUTE ||
    pathname.startsWith(`${DEVICES_ROUTE}/`)
  ) {
    return true;
  }
  if (pathname === WORKSPACES_ROUTE || pathname.startsWith(`${WORKSPACES_ROUTE}/`)) {
    return isCustomerRole(role);
  }
  if (pathname === "/activity" || pathname.startsWith("/activity/")) {
    return false;
  }
  if (
    pathname.startsWith("/admin/admins") ||
    pathname.startsWith("/admin/billing") ||
    pathname.startsWith("/admin/plans")
  ) {
    return role === "super_admin";
  }
  if (pathname.startsWith("/admin")) {
    return isAdminRole(role);
  }
  return isCustomerRole(role);
}

