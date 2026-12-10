"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ArrowRightLeft, Building2, Check, CheckCircle2, Pencil, Plus, UserPlus, Users, X } from "lucide-react";
import { CustomerShell } from "@/components/layout/customer-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ADMIN_ROUTES, AUTH_ROUTES, isAdminRole } from "@/config/routes";
import { useAuth } from "@/features/auth/auth-context";
import { ApiError, api } from "@/lib/api";

interface WorkspaceItem {
  id: string;
  name: string;
  role: string;
  is_current: boolean;
  plan_name: string;
  member_count: number;
  created_at: string;
}

interface WorkspaceMember {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
}

function WorkspacesContent() {
  const { refreshAuth } = useAuth();
  const [workspaces, setWorkspaces] = useState<WorkspaceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [newName, setNewName] = useState("");
  const [creating, setCreating] = useState(false);
  const [switchingId, setSwitchingId] = useState<string | null>(null);

  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [editingWsId, setEditingWsId] = useState<string | null>(null);
  const [editingWsName, setEditingWsName] = useState("");
  const [savingWsName, setSavingWsName] = useState(false);
  const [membersByWs, setMembersByWs] = useState<Record<string, WorkspaceMember[]>>({});
  const [memberEmail, setMemberEmail] = useState("");
  const [memberName, setMemberName] = useState("");
  const [addingMember, setAddingMember] = useState(false);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function loadWorkspaces() {
    const rows = await api.get<WorkspaceItem[]>("/auth/workspaces", {
      suppressUnauthorizedRedirect: true,
    });
    setWorkspaces(rows);
  }

  useEffect(() => {
    let active = true;
    api
      .get<WorkspaceItem[]>("/auth/workspaces", { suppressUnauthorizedRedirect: true })
      .then((rows) => {
        if (active) setWorkspaces(rows);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load workspaces.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleCreateWorkspace(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setCreating(true);
    try {
      const created = await api.post<WorkspaceItem>(
        "/auth/workspaces",
        { name: newName },
        { suppressUnauthorizedRedirect: true },
      );
      setNewName("");
      await loadWorkspaces();
      await refreshAuth();
      setMessage(`Created and switched to "${created.name}".`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create workspace.");
    } finally {
      setCreating(false);
    }
  }

  async function handleSwitch(id: string) {
    setError(null);
    setMessage(null);
    setSwitchingId(id);
    try {
      await api.post(`/auth/workspaces/${id}/switch`, undefined, {
        suppressUnauthorizedRedirect: true,
      });
      await loadWorkspaces();
      await refreshAuth();
      setMessage("Switched active workspace.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not switch workspace.");
    } finally {
      setSwitchingId(null);
    }
  }

  async function handleRenameWorkspace(e: FormEvent<HTMLFormElement>, ws: WorkspaceItem) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setSavingWsName(true);
    try {
      const updated = await api.patch<WorkspaceItem>(
        `/auth/workspaces/${ws.id}`,
        { name: editingWsName },
        { suppressUnauthorizedRedirect: true },
      );
      setWorkspaces((prev) => prev.map((item) => (item.id === ws.id ? updated : item)));
      setEditingWsId(null);
      if (ws.is_current) {
        await refreshAuth();
      }
      setMessage(`Renamed workspace to "${updated.name}".`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not rename workspace.");
    } finally {
      setSavingWsName(false);
    }
  }

  async function handleToggleMembers(id: string) {
    if (expandedId === id) {
      setExpandedId(null);
      return;
    }
    setExpandedId(id);
    setError(null);
    try {
      const members = await api.get<WorkspaceMember[]>(`/auth/workspaces/${id}/members`, {
        suppressUnauthorizedRedirect: true,
      });
      setMembersByWs((prev) => ({ ...prev, [id]: members }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load workspace members.");
    }
  }

  async function handleAddMember(e: FormEvent<HTMLFormElement>, wsId: string) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setAddingMember(true);
    try {
      const added = await api.post<WorkspaceMember>(
        `/auth/workspaces/${wsId}/members`,
        { email: memberEmail, full_name: memberName, role: "member" },
        { suppressUnauthorizedRedirect: true },
      );
      setMembersByWs((prev) => ({
        ...prev,
        [wsId]: [...(prev[wsId] ?? []).filter((m) => m.user_id !== added.user_id), added],
      }));
      setMemberEmail("");
      setMemberName("");
      await loadWorkspaces();
      setMessage(`Added ${added.email} to workspace.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add member.");
    } finally {
      setAddingMember(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-foreground">Workspaces</h1>
        <p className="text-sm text-muted-foreground">
          Each business workspace has its own leads, outreach, billing, and team members.
        </p>
      </div>

      {message && (
        <div className="rounded-xl border border-lime-500/30 bg-lime-50 px-4 py-2.5 text-sm text-lime-800 dark:bg-lime-950/60 dark:text-lime-200">
          {message}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-red-500/30 bg-red-50 px-4 py-2.5 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-200">
          {error}
        </div>
      )}

      <Card className="border-border/80 bg-card">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <Plus className="size-5 text-primary dark:text-lime-400" />
            Create New Business Workspace
          </CardTitle>
          <CardDescription>
            Launch a separate workspace for another business, billed independently.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={(e) => void handleCreateWorkspace(e)} className="flex flex-wrap items-end gap-3">
            <div className="grid min-w-[240px] flex-1 gap-1.5">
              <Label htmlFor="ws-name">Business / Workspace name</Label>
              <Input
                id="ws-name"
                required
                minLength={2}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. Nile Valley Textiles"
              />
            </div>
            <Button type="submit" disabled={creating}>
              <Plus className="mr-1.5 size-4" />
              {creating ? "Creating..." : "Create Workspace"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <div className="space-y-4">
        {loading ? (
          <p className="text-sm text-muted-foreground">Loading workspaces...</p>
        ) : (
          workspaces.map((ws) => {
            const members = membersByWs[ws.id] ?? [];
            const isExpanded = expandedId === ws.id;

            return (
              <Card key={ws.id} className="border-border/80 bg-card">
                <CardContent className="space-y-4 pt-6">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Building2 className="size-4 text-primary" />
                        {editingWsId === ws.id ? (
                          <form
                            onSubmit={(e) => void handleRenameWorkspace(e, ws)}
                            className="flex flex-wrap items-center gap-1.5"
                          >
                            <Input
                              required
                              minLength={2}
                              value={editingWsName}
                              onChange={(e) => setEditingWsName(e.target.value)}
                              className="h-8 w-56 text-sm"
                              autoFocus
                            />
                            <Button type="submit" size="icon" className="size-8" disabled={savingWsName} aria-label="Save name">
                              <Check className="size-3.5" />
                            </Button>
                            <Button
                              type="button"
                              size="icon"
                              variant="ghost"
                              className="size-8"
                              onClick={() => setEditingWsId(null)}
                              aria-label="Cancel rename"
                            >
                              <X className="size-3.5" />
                            </Button>
                          </form>
                        ) : (
                          <span className="text-base font-bold text-foreground">{ws.name}</span>
                        )}
                        {ws.is_current && (
                          <Badge className="bg-primary/15 text-xs text-primary dark:text-lime-300">
                            <CheckCircle2 className="mr-1 size-3" />
                            Active
                          </Badge>
                        )}
                        <Badge variant="outline" className="capitalize">
                          {ws.role}
                        </Badge>
                        <Badge variant="secondary">{ws.plan_name} plan</Badge>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {ws.member_count} {ws.member_count === 1 ? "member" : "members"} · Created{" "}
                        {new Date(ws.created_at).toLocaleDateString()}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {ws.role === "owner" && editingWsId !== ws.id && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => {
                            setEditingWsId(ws.id);
                            setEditingWsName(ws.name);
                          }}
                        >
                          <Pencil className="mr-1.5 size-3.5" />
                          Edit
                        </Button>
                      )}
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => void handleToggleMembers(ws.id)}
                      >
                        <Users className="mr-1.5 size-3.5" />
                        {isExpanded ? "Hide Team" : "Team"}
                      </Button>
                      {!ws.is_current && (
                        <Button
                          type="button"
                          size="sm"
                          disabled={switchingId === ws.id}
                          onClick={() => void handleSwitch(ws.id)}
                        >
                          <ArrowRightLeft className="mr-1.5 size-3.5" />
                          {switchingId === ws.id ? "Switching..." : "Switch"}
                        </Button>
                      )}
                    </div>
                  </div>

                  {isExpanded && (
                    <div className="space-y-4 border-t border-border/70 pt-4">
                      <div className="space-y-2">
                        <p className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                          Workspace Members
                        </p>
                        {members.map((m) => (
                          <div
                            key={m.user_id}
                            className="flex items-center justify-between rounded-lg border border-border/60 bg-surface/40 px-3 py-2 text-xs"
                          >
                            <div>
                              <span className="font-semibold text-foreground">{m.full_name}</span>
                              <span className="ml-2 text-muted-foreground">{m.email}</span>
                            </div>
                            <Badge variant="outline" className="capitalize">
                              {m.role}
                            </Badge>
                          </div>
                        ))}
                      </div>

                      {ws.role === "owner" && (
                        <form
                          onSubmit={(e) => void handleAddMember(e, ws.id)}
                          className="flex flex-wrap items-end gap-2 rounded-xl border border-border/60 bg-surface/30 p-3"
                        >
                          <div className="grid min-w-[160px] flex-1 gap-1">
                            <Label className="text-xs">Employee Name</Label>
                            <Input
                              required
                              value={memberName}
                              onChange={(e) => setMemberName(e.target.value)}
                              placeholder="Sara Ali"
                              className="h-8 text-xs"
                            />
                          </div>
                          <div className="grid min-w-[200px] flex-1 gap-1">
                            <Label className="text-xs">Employee Email</Label>
                            <Input
                              type="email"
                              required
                              value={memberEmail}
                              onChange={(e) => setMemberEmail(e.target.value)}
                              placeholder="sara@business.com"
                              className="h-8 text-xs"
                            />
                          </div>
                          <Button type="submit" size="sm" disabled={addingMember} className="h-8">
                            <UserPlus className="mr-1.5 size-3.5" />
                            {addingMember ? "Adding..." : "Add Member"}
                          </Button>
                        </form>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })
        )}
      </div>
    </div>
  );
}

export default function WorkspacesPage() {
  const { user, isAuthenticated, isLoading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.replace(`${AUTH_ROUTES.login}?next=/workspaces`);
    } else if (!isLoading && user && isAdminRole(user.role)) {
      router.replace(ADMIN_ROUTES.dashboard);
    }
  }, [isLoading, isAuthenticated, user, router]);

  if (isLoading || !isAuthenticated || !user || isAdminRole(user.role)) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-sm text-muted-foreground">
        Loading workspaces...
      </div>
    );
  }

  return (
    <CustomerShell>
      <WorkspacesContent />
    </CustomerShell>
  );
}
