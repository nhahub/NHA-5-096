"""Pydantic schemas for authentication & security endpoints."""

import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    company_name: str = Field(min_length=1, max_length=160)


class SendEmailOtpRequest(BaseModel):
    email: EmailStr


class RegisterVerifyOtpRequest(RegisterRequest):
    otp: str = Field(min_length=4, max_length=12)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class AuthUserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    avatar_url: str | None = None
    role: str
    tenant_id: uuid.UUID


class ConnectedEmailOut(BaseModel):
    provider: Literal["gmail", "microsoft", "linkedin"]
    email: str
    status: str = "connected"
    connected_at: str


class ProfileResponse(BaseModel):
    id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    full_name: str
    phone: str
    avatar_url: str | None = None
    role: str
    tenant_id: uuid.UUID
    tenant_name: str
    connected_emails: list[ConnectedEmailOut] = []
    mfa_enabled: bool = False
    auth_provider: str = "local"


class ProfileUpdateRequest(BaseModel):
    email: EmailStr | None = None
    first_name: str | None = Field(default=None, max_length=80)
    last_name: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=40)


class ConnectEmailRequest(BaseModel):
    provider: Literal["gmail", "microsoft", "linkedin"]
    email: EmailStr


class WorkspaceMemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    role: str
    is_current: bool
    plan_name: str = "Starter"
    member_count: int = 1
    created_at: str


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class WorkspaceUpdateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class WorkspaceMemberAddRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["owner", "member"] = "member"
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserDeviceOut(BaseModel):
    id: uuid.UUID
    device_name: str
    user_agent: str
    ip_address: str
    last_seen_at: str
    created_at: str
    is_current: bool = False


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class ToggleMfaRequest(BaseModel):
    enabled: bool


class AuthTenantOut(BaseModel):
    id: uuid.UUID
    name: str


class AuthMeResponse(BaseModel):
    user: AuthUserOut
    tenant: AuthTenantOut
    tenant_id: uuid.UUID
    onboarding_completed: bool
    auth_provider: str = "local"


class AuthMessageResponse(BaseModel):
    ok: bool = True
    message: str


class SecurityStatusResponse(BaseModel):
    auth0_enabled: bool
    email: str
    mfa_enabled: bool
    passkeys_enabled: bool
