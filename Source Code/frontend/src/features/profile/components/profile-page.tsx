"use client";

import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Camera,
  CheckCircle2,
  Mail,
  Phone,
  Save,
  Trash2,
  Unlink,
  User,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/features/auth/auth-context";
import { SecuritySettingsPanel } from "@/features/auth/components/security-settings-panel";
import { ApiError, api } from "@/lib/api";

type EmailProvider = "gmail" | "microsoft" | "linkedin";

interface ConnectedEmail {
  provider: EmailProvider;
  email: string;
  status: string;
  connected_at: string;
}

interface ProfileData {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  phone: string;
  avatar_url: string | null;
  role: string;
  tenant_id: string;
  tenant_name: string;
  connected_emails: ConnectedEmail[];
  mfa_enabled: boolean;
  auth_provider: string;
}

const EMAIL_PROVIDERS: { id: EmailProvider; label: string; description: string; placeholder: string }[] = [
  {
    id: "gmail",
    label: "Gmail / Google Workspace",
    description: "Connect your Google account via Auth0 for outreach & alerts",
    placeholder: "you@gmail.com",
  },
  {
    id: "microsoft",
    label: "Microsoft Outlook / 365",
    description: "Connect your Microsoft account via Auth0",
    placeholder: "you@outlook.com",
  },
  {
    id: "linkedin",
    label: "LinkedIn",
    description: "Connect your LinkedIn account via Auth0",
    placeholder: "you@company.com",
  },
];

export function ProfilePageContent() {
  const { user, refreshAuth } = useAuth();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [profile, setProfile] = useState<ProfileData | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);

  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");

  const [connectingProvider, setConnectingProvider] = useState<EmailProvider | null>(null);
  const [connectEmailValue, setConnectEmailValue] = useState("");
  const [savingConnection, setSavingConnection] = useState(false);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function applyProfile(data: ProfileData) {
    setProfile(data);
    setFirstName(data.first_name);
    setLastName(data.last_name);
    setEmail(data.email);
    setPhone(data.phone);
  }

  useEffect(() => {
    let active = true;
    api
      .get<ProfileData>("/auth/profile", { suppressUnauthorizedRedirect: true })
      .then((data) => {
        if (!active) return;
        applyProfile(data);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof ApiError ? err.message : "Could not load profile.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleSaveProfile(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setSaving(true);
    try {
      const updated = await api.patch<ProfileData>(
        "/auth/profile",
        {
          first_name: firstName,
          last_name: lastName,
          email,
          phone,
        },
        { suppressUnauthorizedRedirect: true },
      );
      applyProfile(updated);
      await refreshAuth();
      setMessage("Profile updated successfully.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save profile.");
    } finally {
      setSaving(false);
    }
  }

  async function handleAvatarChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setMessage(null);
    setUploadingAvatar(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("/api/v1/auth/profile/avatar", {
        method: "POST",
        body: formData,
        credentials: "include",
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: string; message?: string } | null;
        throw new Error(body?.detail || body?.message || "Could not upload avatar.");
      }
      const updated = (await res.json()) as ProfileData;
      applyProfile(updated);
      await refreshAuth();
      setMessage("Profile picture updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not upload profile picture.");
    } finally {
      setUploadingAvatar(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleRemoveAvatar() {
    setError(null);
    setMessage(null);
    setUploadingAvatar(true);
    try {
      const updated = await api.delete<ProfileData>("/auth/profile/avatar", {
        suppressUnauthorizedRedirect: true,
      });
      applyProfile(updated);
      await refreshAuth();
      setMessage("Profile picture removed.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not remove profile picture.");
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleConnectEmail(e: FormEvent<HTMLFormElement>, provider: EmailProvider) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setSavingConnection(true);
    try {
      const updated = await api.post<ProfileData>(
        "/auth/profile/email-connections",
        { provider, email: connectEmailValue },
        { suppressUnauthorizedRedirect: true },
      );
      applyProfile(updated);
      setConnectingProvider(null);
      setConnectEmailValue("");
      setMessage(`Connected ${provider} email account.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not connect email account.");
    } finally {
      setSavingConnection(false);
    }
  }

  async function handleDisconnectEmail(provider: EmailProvider) {
    setError(null);
    setMessage(null);
    try {
      const updated = await api.delete<ProfileData>(`/auth/profile/email-connections/${provider}`, {
        suppressUnauthorizedRedirect: true,
      });
      applyProfile(updated);
      setMessage(`Disconnected ${provider} email account.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not disconnect email account.");
    }
  }

  const initials = `${(firstName || user?.fullName || "N")[0] ?? "N"}${(lastName || "")[0] ?? ""}`.toUpperCase();

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-foreground">Profile & Account Settings</h1>
        <p className="text-sm text-muted-foreground">
          Manage your personal details, connected accounts, and security preferences.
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

      {/* Personal Information & Profile Picture */}
      <Card className="border-border/80 bg-card">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <User className="size-5 text-primary dark:text-lime-400" />
            Personal Information
          </CardTitle>
          <CardDescription>
            Update your name, email address, phone number, and profile picture.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          <div className="flex flex-wrap items-center gap-5 border-b border-border/70 pb-6">
            <div className="relative flex size-20 shrink-0 items-center justify-center overflow-hidden rounded-full border-2 border-primary/30 bg-primary/10 text-xl font-bold text-primary dark:text-lime-300">
              {profile?.avatar_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={profile.avatar_url}
                  alt={profile.full_name || "Profile picture"}
                  className="size-full object-cover"
                />
              ) : (
                <span>{initials}</span>
              )}
            </div>
            <div className="space-y-2">
              <p className="text-sm font-semibold text-foreground">Profile Picture</p>
              <p className="text-xs text-muted-foreground">PNG, JPG, WEBP, or GIF up to 2 MB.</p>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/gif"
                  onChange={(e) => void handleAvatarChange(e)}
                  className="hidden"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={uploadingAvatar || loading}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Camera className="mr-1.5 size-3.5" />
                  {uploadingAvatar ? "Uploading..." : "Upload Photo"}
                </Button>
                {profile?.avatar_url && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={uploadingAvatar}
                    onClick={() => void handleRemoveAvatar()}
                    className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                  >
                    <Trash2 className="mr-1.5 size-3.5" />
                    Remove
                  </Button>
                )}
              </div>
            </div>
          </div>

          <form onSubmit={(e) => void handleSaveProfile(e)} className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor="profile-first-name">First name</Label>
                <Input
                  id="profile-first-name"
                  value={firstName}
                  onChange={(e) => setFirstName(e.target.value)}
                  placeholder="Ahmed"
                  disabled={loading}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="profile-last-name">Last name</Label>
                <Input
                  id="profile-last-name"
                  value={lastName}
                  onChange={(e) => setLastName(e.target.value)}
                  placeholder="Hassan"
                  disabled={loading}
                />
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor="profile-email">Email address</Label>
                <div className="relative">
                  <Mail className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="profile-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="pl-9"
                    disabled={loading}
                  />
                </div>
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="profile-phone">Phone number</Label>
                <div className="relative">
                  <Phone className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    id="profile-phone"
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="+20 10 0000 0000"
                    className="pl-9"
                    disabled={loading}
                  />
                </div>
              </div>
            </div>

            <div className="flex justify-end">
              <Button type="submit" disabled={saving || loading}>
                <Save className="mr-2 size-4" />
                {saving ? "Saving..." : "Save Profile"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {/* Email Connections */}
      <Card className="border-border/80 bg-card">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <Mail className="size-5 text-primary dark:text-lime-400" />
            Email Connections
          </CardTitle>
          <CardDescription>
            Connect your Gmail, Microsoft Outlook, or custom email accounts to your profile.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          {EMAIL_PROVIDERS.map((provider) => {
            const connected = profile?.connected_emails.find((c) => c.provider === provider.id);
            const isEditing = connectingProvider === provider.id;

            return (
              <div
                key={provider.id}
                className="flex flex-col justify-between gap-3 rounded-xl border border-border/80 bg-surface/40 p-4"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold text-foreground">{provider.label}</p>
                    <p className="text-xs text-muted-foreground">{provider.description}</p>
                  </div>
                  {connected ? (
                    <Badge className="shrink-0 bg-primary/15 text-primary dark:text-lime-300">
                      <CheckCircle2 className="mr-1 size-3" />
                      Connected
                    </Badge>
                  ) : (
                    <Badge variant="secondary" className="shrink-0">
                      Not connected
                    </Badge>
                  )}
                </div>

                {connected && !isEditing && (
                  <div className="flex items-center justify-between gap-2 rounded-lg border border-border/60 bg-background/70 px-3 py-2">
                    <span className="truncate text-xs font-medium text-foreground">{connected.email}</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => void handleDisconnectEmail(provider.id)}
                      className="h-7 px-2 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
                    >
                      <Unlink className="mr-1 size-3" />
                      Disconnect
                    </Button>
                  </div>
                )}

                {isEditing ? (
                  <form
                    onSubmit={(e) => void handleConnectEmail(e, provider.id)}
                    className="flex items-center gap-2"
                  >
                    <Input
                      type="email"
                      required
                      value={connectEmailValue}
                      onChange={(e) => setConnectEmailValue(e.target.value)}
                      placeholder={provider.placeholder}
                      className="h-8 text-xs"
                    />
                    <Button type="submit" size="sm" disabled={savingConnection} className="h-8 px-3 text-xs">
                      {savingConnection ? "..." : "Save"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setConnectingProvider(null);
                        setConnectEmailValue("");
                      }}
                      className="h-8 px-2 text-xs"
                    >
                      Cancel
                    </Button>
                  </form>
                ) : (
                  !connected && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setConnectingProvider(provider.id);
                        setConnectEmailValue(email || "");
                      }}
                      className="w-full"
                    >
                      <Mail className="mr-1.5 size-3.5" />
                      Connect {provider.label.split(" ")[0]}
                    </Button>
                  )
                )}
              </div>
            );
          })}
        </CardContent>
      </Card>

      {/* Security & Authentication (moved from sidebar into Profile) */}
      <Card className="border-border/80 bg-card">
        <CardContent className="pt-6">
          <SecuritySettingsPanel />
        </CardContent>
      </Card>
    </div>
  );
}
