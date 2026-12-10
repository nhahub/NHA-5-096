"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Copy, KeyRound, Loader2, ShieldCheck, UserPlus, UserX } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatWhen } from "@/features/admin/moderation-types";
import { ApiError, api } from "@/lib/api";

// Shapes of /api/v1/admin/admins (backend/app/api/admin_admins.py, CONTRACTS section 11).
interface PlatformAdmin {
  id: string;
  email: string;
  full_name: string;
  role: "platform_admin" | "super_admin";
  created_at: string;
  disabled_at: string | null;
  disabled_reason: string | null;
  is_you: boolean;
}

interface AdminWithPassword {
  admin: PlatformAdmin;
  temporary_password: string;
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/** The one-time password, shown once with a copy button. */
function PasswordNotice({ result, onClose }: { result: AdminWithPassword; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div
      role="status"
      className="space-y-2 rounded-xl border border-primary/30 bg-primary/5 p-4 text-sm text-foreground"
    >
      <p className="font-semibold">Temporary password for {result.admin.email}</p>
      <div className="flex flex-wrap items-center gap-2">
        <code className="rounded-md border border-border bg-background px-2 py-1 font-mono text-sm select-all">
          {result.temporary_password}
        </code>
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            void navigator.clipboard.writeText(result.temporary_password).then(() => setCopied(true));
          }}
        >
          {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        Send it to them privately. It is shown only now and stored only as a hash; if it is lost, reset it.
      </p>
      <Button size="sm" variant="ghost" onClick={onClose}>
        Done
      </Button>
    </div>
  );
}

export function AdminManagement() {
  const [admins, setAdmins] = useState<PlatformAdmin[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<AdminWithPassword | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setAdmins((await api.get<{ items: PlatformAdmin[] }>("/admin/admins")).items);
    } catch (err) {
      setError(errorText(err, "Could not load admins."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void Promise.resolve().then(() => load());
  }, [load]);

  async function run(key: string, action: () => Promise<void>) {
    setBusy(key);
    setError(null);
    try {
      await action();
      await load();
    } catch (err) {
      setError(errorText(err, "That did not work. Try again."));
    } finally {
      setBusy(null);
    }
  }

  function addAdmin(e: React.FormEvent) {
    e.preventDefault();
    void run("create", async () => {
      const res = await api.post<AdminWithPassword>("/admin/admins", {
        email: email.trim(),
        full_name: fullName.trim(),
      });
      setResult(res);
      setEmail("");
      setFullName("");
    });
  }

  function resetPassword(admin: PlatformAdmin) {
    if (!window.confirm(`Reset the password for ${admin.email}? Their current password stops working.`)) return;
    void run(`reset:${admin.id}`, async () => {
      setResult(await api.post<AdminWithPassword>(`/admin/admins/${admin.id}/reset-password`, {}));
    });
  }

  function disable(admin: PlatformAdmin) {
    const reason = window.prompt(`Why are you disabling ${admin.email}? (They can no longer log in.)`);
    if (!reason || reason.trim().length < 3) return;
    void run(`disable:${admin.id}`, async () => {
      await api.post(`/admin/admins/${admin.id}/disable`, { reason: reason.trim() });
    });
  }

  function enable(admin: PlatformAdmin) {
    void run(`enable:${admin.id}`, async () => {
      await api.post(`/admin/admins/${admin.id}/enable`, {});
    });
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
          <ShieldCheck className="size-5 text-primary" /> Admin Management
        </h1>
        <p className="text-sm text-muted-foreground">
          Add NEXUS team members as Admins. Admins review moderation flags, warn and ban customers. Only Super
          Admins can lift bans, suspend workspaces, see the audit log, and manage admins.
        </p>
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}
      {result && <PasswordNotice result={result} onClose={() => setResult(null)} />}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <UserPlus className="size-4" /> Add an admin
          </CardTitle>
          <CardDescription>
            They get a temporary password that you send them. New Super Admins can only be created on the server.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={addAdmin} className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
            <div className="grid gap-1.5">
              <Label htmlFor="admin-name">Full name</Label>
              <Input
                id="admin-name"
                dir="auto"
                required
                minLength={2}
                maxLength={120}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Sara Ahmed"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="admin-email">Email</Label>
              <Input
                id="admin-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="sara@company.com"
              />
            </div>
            <Button type="submit" disabled={busy === "create"}>
              {busy === "create" ? <Loader2 className="size-4 animate-spin" /> : <UserPlus className="size-4" />}
              Add admin
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Admins</CardTitle>
          <CardDescription>Everyone who can open the admin portal.</CardDescription>
        </CardHeader>
        <CardContent>
          {loading && !admins ? (
            <div className="flex justify-center py-8 text-muted-foreground">
              <Loader2 className="size-5 animate-spin" />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted-foreground">
                    <th className="py-2 pr-3 font-medium">Name</th>
                    <th className="py-2 pr-3 font-medium">Role</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Added</th>
                    <th className="py-2 font-medium sr-only">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {(admins ?? []).map((a) => {
                    const isSuper = a.role === "super_admin";
                    return (
                      <tr key={a.id} className="border-b border-border/60 last:border-0">
                        <td className="py-2.5 pr-3">
                          <p dir="auto" className="font-medium text-foreground">
                            {a.full_name || "—"} {a.is_you && <span className="text-xs text-muted-foreground">(you)</span>}
                          </p>
                          <p className="text-xs text-muted-foreground">{a.email}</p>
                        </td>
                        <td className="py-2.5 pr-3">
                          <Badge variant={isSuper ? "default" : "outline"}>{isSuper ? "Super Admin" : "Admin"}</Badge>
                        </td>
                        <td className="py-2.5 pr-3">
                          {a.disabled_at ? (
                            <span className="text-destructive" title={a.disabled_reason ?? undefined}>
                              Disabled
                            </span>
                          ) : (
                            <span className="text-muted-foreground">Active</span>
                          )}
                        </td>
                        <td className="py-2.5 pr-3 text-xs text-muted-foreground">{formatWhen(a.created_at)}</td>
                        <td className="py-2.5">
                          {isSuper ? (
                            <span className="text-xs text-muted-foreground">Managed on the server</span>
                          ) : (
                            <div className="flex flex-wrap justify-end gap-1.5">
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={busy !== null}
                                onClick={() => resetPassword(a)}
                              >
                                <KeyRound className="size-3.5" /> Reset password
                              </Button>
                              {a.disabled_at ? (
                                <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => enable(a)}>
                                  <Check className="size-3.5" /> Enable
                                </Button>
                              ) : (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  className="text-destructive"
                                  disabled={busy !== null}
                                  onClick={() => disable(a)}
                                >
                                  <UserX className="size-3.5" /> Disable
                                </Button>
                              )}
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
