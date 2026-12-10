"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Building2, ChevronsUpDown, LogOut, MonitorSmartphone, User } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { AUTH_ROUTES, DEVICES_ROUTE, PROFILE_ROUTE, WORKSPACES_ROUTE } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { cn } from "@/lib/utils";

interface SidebarAccountMenuProps {
  collapsed?: boolean;
  isCustomer?: boolean;
}

export function SidebarAccountMenu({ collapsed = false, isCustomer = false }: SidebarAccountMenuProps) {
  const { user, logout } = useAuth();
  const router = useRouter();

  const displayName = user?.fullName?.trim() || "Account";
  const initial = (displayName[0] ?? "N").toUpperCase();

  async function handleLogout() {
    await logout();
    router.replace(AUTH_ROUTES.login);
  }

  const avatar = (
    <div className="flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-full border border-primary/25 bg-primary/12 text-xs font-bold text-primary dark:text-lime-300">
      {user?.avatarUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={user.avatarUrl} alt={displayName} className="size-full object-cover" />
      ) : (
        <span>{initial}</span>
      )}
    </div>
  );

  return (
    <div className="border-t border-border p-3">
      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <button
              type="button"
              className={cn(
                "flex w-full cursor-pointer items-center rounded-xl p-2 text-left transition-colors hover:bg-surface-secondary",
                collapsed ? "justify-center" : "gap-2.5",
              )}
            >
              {avatar}
              {!collapsed && (
                <>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-semibold text-foreground">{displayName}</p>
                    <p className="truncate text-[11px] text-muted-foreground">{user?.email}</p>
                  </div>
                  <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" />
                </>
              )}
            </button>
          }
        />
        <DropdownMenuContent side="top" align="start" sideOffset={8} className="w-60 rounded-xl p-1.5">
          <div className="flex items-center gap-2.5 px-2.5 py-2">
            {avatar}
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-foreground">{displayName}</p>
              <p className="truncate text-xs text-muted-foreground">{user?.email}</p>
            </div>
          </div>
          <DropdownMenuSeparator />
          <DropdownMenuItem className="cursor-pointer rounded-lg" render={<Link href={PROFILE_ROUTE} />}>
            <User className="mr-2 size-4" />
            Profile
          </DropdownMenuItem>
          <DropdownMenuItem className="cursor-pointer rounded-lg" render={<Link href={DEVICES_ROUTE} />}>
            <MonitorSmartphone className="mr-2 size-4" />
            My Devices
          </DropdownMenuItem>
          {isCustomer && (
            <DropdownMenuItem className="cursor-pointer rounded-lg" render={<Link href={WORKSPACES_ROUTE} />}>
              <Building2 className="mr-2 size-4" />
              Workspaces
            </DropdownMenuItem>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onClick={() => void handleLogout()}
            className="cursor-pointer rounded-lg text-destructive focus:text-destructive"
          >
            <LogOut className="mr-2 size-4" />
            Log out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
