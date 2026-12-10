"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Globe, MonitorSmartphone, Trash2 } from "lucide-react";
import { AdminShell } from "@/components/layout/admin-shell";
import { CustomerShell } from "@/components/layout/customer-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { AUTH_ROUTES, isAdminRole } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { ApiError, api } from "@/lib/api";

interface DeviceItem {
  id: string;
  device_name: string;
  user_agent: string;
  ip_address: string;
  last_seen_at: string;
  created_at: string;
  is_current: boolean;
}

function DevicesContent() {
  const [devices, setDevices] = useState<DeviceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api
      .get<DeviceItem[]>("/auth/devices", { suppressUnauthorizedRedirect: true })
      .then((rows) => {
        if (active) setDevices(rows);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load devices.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleRemove(id: string) {
    setError(null);
    try {
      await api.delete(`/auth/devices/${id}`, { suppressUnauthorizedRedirect: true });
      setDevices((prev) => prev.filter((d) => d.id !== id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not remove device.");
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-foreground">My Devices</h1>
        <p className="text-sm text-muted-foreground">
          Browsers and devices that have signed in to your NEXUS account.
        </p>
      </div>

      {error && (
        <div className="rounded-xl border border-red-500/30 bg-red-50 px-4 py-2.5 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-200">
          {error}
        </div>
      )}

      <Card className="border-border/80 bg-card">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <MonitorSmartphone className="size-5 text-primary dark:text-lime-400" />
            Active & Recent Devices
          </CardTitle>
          <CardDescription>Remove unrecognized devices to keep your account secure.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {loading ? (
            <p className="text-sm text-muted-foreground">Loading devices...</p>
          ) : devices.length === 0 ? (
            <p className="text-sm text-muted-foreground">No devices recorded yet.</p>
          ) : (
            devices.map((device) => (
              <div
                key={device.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/70 bg-surface/40 p-4"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2">
                    <p className="text-sm font-semibold text-foreground">{device.device_name}</p>
                    {device.is_current && (
                      <Badge className="bg-primary/15 text-xs text-primary dark:text-lime-300">
                        Current device
                      </Badge>
                    )}
                  </div>
                  <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Globe className="size-3.5 shrink-0" />
                    <span>IP {device.ip_address}</span>
                    <span>·</span>
                    <span>Last active {new Date(device.last_seen_at).toLocaleString()}</span>
                  </p>
                </div>
                {!device.is_current && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => void handleRemove(device.id)}
                    className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                  >
                    <Trash2 className="mr-1.5 size-3.5" />
                    Remove
                  </Button>
                )}
              </div>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default function DevicesPage() {
  const { user, isAuthenticated, isLoading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.replace(`${AUTH_ROUTES.login}?next=/devices`);
    }
  }, [isLoading, isAuthenticated, router]);

  if (isLoading || !isAuthenticated || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        Loading devices...
      </div>
    );
  }

  if (isAdminRole(user.role)) {
    return (
      <AdminShell>
        <DevicesContent />
      </AdminShell>
    );
  }

  return (
    <CustomerShell>
      <DevicesContent />
    </CustomerShell>
  );
}
