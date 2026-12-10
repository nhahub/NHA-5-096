"use client";

import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, Loader2, UserPlus, UsersRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api } from "@/lib/api";

interface WorkspaceItem {
  id: string;
  name: string;
  role: string;
  is_current: boolean;
  member_count: number;
}

interface WorkspaceMember {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
}

export default function TeamPage() {
  const [workspace, setWorkspace] = useState<WorkspaceItem | null>(null);
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [memberName, setMemberName] = useState("");
  const [memberEmail, setMemberEmail] = useState("");
  const [adding, setAdding] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const rows = await api.get<WorkspaceItem[]>("/auth/workspaces", {
          suppressUnauthorizedRedirect: true,
        });
        const current = rows.find((w) => w.is_current) ?? rows[0] ?? null;
        if (!active) return;
        setWorkspace(current);
        if (current) {
          const list = await api.get<WorkspaceMember[]>(`/auth/workspaces/${current.id}/members`, {
            suppressUnauthorizedRedirect: true,
          });
          if (active) setMembers(list);
        }
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Could not load team members.");
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  async function handleAddMember(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!workspace) return;
    setError(null);
    setMessage(null);
    setAdding(true);
    try {
      const added = await api.post<WorkspaceMember>(
        `/auth/workspaces/${workspace.id}/members`,
        { email: memberEmail.trim(), full_name: memberName.trim(), role: "member" },
        { suppressUnauthorizedRedirect: true },
      );
      setMembers((prev) => [...prev.filter((m) => m.user_id !== added.user_id), added]);
      setMemberName("");
      setMemberEmail("");
      setMessage(`Added ${added.full_name || added.email} to ${workspace.name}.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add team member.");
    } finally {
      setAdding(false);
    }
  }

  const isOwner = workspace?.role === "owner";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-foreground">
          <UsersRound className="size-5 text-primary dark:text-lime-400" />
          Team
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {workspace
            ? `Manage team members for ${workspace.name}.`
            : "Manage your workspace team members."}
        </p>
      </div>

      {message && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          <CheckCircle2 className="size-4 shrink-0" />
          <span>{message}</span>
        </div>
      )}

      {error && (
        <p className="rounded-lg border border-red-500/30 bg-red-50 px-4 py-3 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-200">
          {error}
        </p>
      )}

      {loading ? (
        <div className="flex min-h-[180px] items-center justify-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-4 animate-spin text-primary" />
          Loading team...
        </div>
      ) : !workspace ? (
        <Card className="border-border/80 bg-card">
          <CardContent className="p-6 text-sm text-muted-foreground">
            Sign in with a customer workspace account to manage team members.
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-6">
          <Card className="border-border/80 bg-card">
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Workspace Members ({members.length})</CardTitle>
              <CardDescription className="text-xs">
                People who have access to {workspace.name}.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {members.map((m) => (
                <div
                  key={m.user_id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-border/70 bg-surface/50 px-3.5 py-2.5 text-sm dark:border-[#223D27] dark:bg-[#0A140C]/55"
                >
                  <div>
                    <p className="font-semibold text-foreground">{m.full_name || m.email}</p>
                    <p className="text-xs text-muted-foreground">{m.email}</p>
                  </div>
                  <Badge variant={m.role === "owner" ? "default" : "secondary"} className="capitalize">
                    {m.role}
                  </Badge>
                </div>
              ))}
            </CardContent>
          </Card>

          {isOwner && (
            <Card className="border-border/80 bg-card">
              <CardHeader className="pb-3">
                <CardTitle className="flex items-center gap-2 text-base">
                  <UserPlus className="size-4 text-primary dark:text-lime-400" />
                  Add Team Member
                </CardTitle>
                <CardDescription className="text-xs">
                  Invite a colleague to collaborate in {workspace.name}.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleAddMember} className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
                  <div className="grid gap-1.5">
                    <Label htmlFor="team-member-name" className="text-xs">
                      Employee Name
                    </Label>
                    <Input
                      id="team-member-name"
                      required
                      placeholder="Sara Ali"
                      value={memberName}
                      onChange={(e) => setMemberName(e.target.value)}
                    />
                  </div>
                  <div className="grid gap-1.5">
                    <Label htmlFor="team-member-email" className="text-xs">
                      Employee Email
                    </Label>
                    <Input
                      id="team-member-email"
                      type="email"
                      required
                      placeholder="sara@business.com"
                      value={memberEmail}
                      onChange={(e) => setMemberEmail(e.target.value)}
                    />
                  </div>
                  <Button type="submit" disabled={adding}>
                    <UserPlus className="mr-1.5 size-4" />
                    {adding ? "Adding..." : "Add Member"}
                  </Button>
                </form>
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
