"""Authentication API routes (P0-4: Hybrid Auth0 + PostgreSQL / Argon2id + httpOnly JWT cookie)."""

import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.errors import AppError
from app.core.security import (
    CurrentUser,
    auth0_exchange_code,
    auth0_forgot_password,
    auth0_password_login,
    auth0_send_email_otp,
    auth0_signup,
    auth0_verify_email_otp,
    blocked_error,
    clear_auth_cookie,
    create_access_token,
    get_current_user,
    hash_password,
    is_auth0_configured,
    set_auth_cookie,
    verify_password,
)
from app.core.tenancy import get_settings_for
from app.db import get_session
from app.models.tenants import ADMIN_ROLES, Tenant, User, UserDevice, WorkspaceMembership
from app.schemas.auth import (
    AuthMeResponse,
    AuthMessageResponse,
    AuthTenantOut,
    AuthUserOut,
    ChangePasswordRequest,
    ConnectedEmailOut,
    ConnectEmailRequest,
    ForgotPasswordRequest,
    LoginRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    RegisterRequest,
    RegisterVerifyOtpRequest,
    SecurityStatusResponse,
    SendEmailOtpRequest,
    ToggleMfaRequest,
    UserDeviceOut,
    WorkspaceCreateRequest,
    WorkspaceMemberAddRequest,
    WorkspaceMemberOut,
    WorkspaceOut,
    WorkspaceUpdateRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])

OAUTH_CONNECTIONS: dict[str, str] = {
    "google": "google-oauth2",
    "linkedin": "linkedin",
    "microsoft": "windowslive",
    "passkey": "Username-Password-Authentication",
}

LOGIN_RATE_LIMIT = 10
LOGIN_RATE_WINDOW_SEC = 60


async def _enforce_login_rate_limit(request: Request) -> None:
    """Simple Redis 10/min per-IP counter; fails open if Redis is unavailable in local/unit test runs."""
    ip = request.client.host if request.client else "unknown"
    key = f"rl:auth:login:{ip}"
    try:
        client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, LOGIN_RATE_WINDOW_SEC)
            if count > LOGIN_RATE_LIMIT:
                raise AppError("rate_limited", "Too many login attempts. Try again in a minute.", 429)
        finally:
            await client.aclose()
    except AppError:
        raise
    except Exception:
        return


def _split_name(user: User) -> tuple[str, str]:
    first = user.first_name.strip()
    last = user.last_name.strip()
    if not first and not last and user.full_name.strip():
        parts = user.full_name.strip().split(None, 1)
        first = parts[0]
        last = parts[1] if len(parts) > 1 else ""
    return first, last


def _build_auth_response(*, user: User, tenant: Tenant, onboarding_completed: bool) -> AuthMeResponse:
    first_name, last_name = _split_name(user)
    return AuthMeResponse(
        user=AuthUserOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            first_name=first_name,
            last_name=last_name,
            phone=user.phone,
            avatar_url=user.avatar_url,
            role=user.role,
            tenant_id=user.tenant_id,
        ),
        tenant=AuthTenantOut(id=tenant.id, name=tenant.name),
        tenant_id=tenant.id,
        onboarding_completed=onboarding_completed,
        auth_provider="auth0" if is_auth0_configured() else "local",
    )


def _build_profile_response(*, user: User, tenant: Tenant) -> ProfileResponse:
    first_name, last_name = _split_name(user)
    connections = [ConnectedEmailOut(**item) for item in (user.connected_emails or [])]
    return ProfileResponse(
        id=user.id,
        email=user.email,
        first_name=first_name,
        last_name=last_name,
        full_name=user.full_name,
        phone=user.phone,
        avatar_url=user.avatar_url,
        role=user.role,
        tenant_id=user.tenant_id,
        tenant_name=tenant.name,
        connected_emails=connections,
        mfa_enabled=bool(user.mfa_enabled or is_auth0_configured()),
        auth_provider="auth0" if is_auth0_configured() else "local",
    )


async def _provision_tenant_and_user(
    *,
    session: AsyncSession,
    response: Response,
    email: str,
    password: str,
    full_name: str,
    company_name: str,
) -> AuthMeResponse:
    if is_auth0_configured():
        await auth0_signup(email=email, password=password, full_name=full_name.strip())
        # Passwords are stored in Auth0; store an unguessable placeholder hash in PostgreSQL.
        stored_hash = hash_password(secrets.token_urlsafe(32))
    else:
        stored_hash = hash_password(password)

    tenant = Tenant(name=company_name.strip())
    session.add(tenant)
    await session.flush()

    user = User(
        tenant_id=tenant.id,
        email=email,
        password_hash=stored_hash,
        full_name=full_name.strip(),
        role="owner",
    )
    session.add(user)
    await session.flush()

    session.add(WorkspaceMembership(user_id=user.id, tenant_id=tenant.id, role="owner"))
    biz_settings = await get_settings_for(session, tenant.id)
    biz_settings.company_name = tenant.name
    await session.commit()
    await session.refresh(user)
    await session.refresh(tenant)

    token = create_access_token(user_id=user.id, tenant_id=tenant.id, role=user.role)
    set_auth_cookie(response, token)
    return _build_auth_response(
        user=user,
        tenant=tenant,
        onboarding_completed=biz_settings.onboarding_completed,
    )


@router.post("/register/send-otp", response_model=AuthMessageResponse)
async def register_send_otp(
    body: SendEmailOtpRequest,
    session: AsyncSession = Depends(get_session),
) -> AuthMessageResponse:
    email = body.email.strip().lower()
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise AppError("email_taken", "An account with this email already exists.", status_code=409)
    if is_auth0_configured():
        await auth0_send_email_otp(email=email)
    return AuthMessageResponse(ok=True, message=f"Verification code sent to {email}.")


@router.post("/register/verify-otp", response_model=AuthMeResponse, status_code=201)
async def register_verify_otp(
    body: RegisterVerifyOtpRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthMeResponse:
    email = body.email.strip().lower()
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise AppError("email_taken", "An account with this email already exists.", status_code=409)
    if is_auth0_configured():
        await auth0_verify_email_otp(email=email, otp=body.otp.strip())
    return await _provision_tenant_and_user(
        session=session,
        response=response,
        email=email,
        password=body.password,
        full_name=body.full_name,
        company_name=body.company_name,
    )


@router.post("/register", response_model=AuthMeResponse, status_code=201)
async def register(
    body: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthMeResponse:
    email = body.email.strip().lower()
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise AppError("email_taken", "An account with this email already exists.", status_code=409)

    return await _provision_tenant_and_user(
        session=session,
        response=response,
        email=email,
        password=body.password,
        full_name=body.full_name,
        company_name=body.company_name,
    )


@router.post("/login", response_model=AuthMeResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthMeResponse:
    await _enforce_login_rate_limit(request)

    email = body.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()

    # NEXUS admins are created on our side (`app.cli.create_admin`, the Admins page), not in Auth0, so their
    # local password counts first. If it does not match, Auth0 still decides (admins who sign in through it).
    local_admin_ok = (
        user is not None and user.role in ADMIN_ROLES and verify_password(body.password, user.password_hash)
    )
    if local_admin_ok:
        pass
    elif is_auth0_configured():
        await auth0_password_login(email=email, password=body.password)
        if user is None:
            # Auto-provision PostgreSQL tenant + user on first Auth0 login
            tenant = Tenant(name=email.split("@")[0].title() + " Workspace")
            session.add(tenant)
            await session.flush()
            user = User(
                tenant_id=tenant.id,
                email=email,
                password_hash=hash_password(secrets.token_urlsafe(32)),
                full_name=email.split("@")[0],
                role="owner",
            )
            session.add(user)
            await session.flush()
            biz_settings = await get_settings_for(session, tenant.id)
            biz_settings.company_name = tenant.name
            await session.commit()
    elif user is None or not verify_password(body.password, user.password_hash):
        raise AppError("invalid_credentials", "Invalid email or password.", status_code=401)
    if user is None:  # unreachable: every branch above either has a user or raised
        raise AppError("invalid_credentials", "Invalid email or password.", status_code=401)

    tenant = (await session.execute(select(Tenant).where(Tenant.id == user.tenant_id))).scalar_one()
    if user.banned_at is not None or tenant.suspended_at is not None:
        raise blocked_error(banned=user.banned_at is not None)
    biz_settings = await get_settings_for(session, tenant.id)
    user.last_login_at = datetime.now(UTC)
    await _record_device(session, user.id, request)
    await session.commit()

    token = create_access_token(user_id=user.id, tenant_id=tenant.id, role=user.role)
    set_auth_cookie(response, token)
    return _build_auth_response(
        user=user,
        tenant=tenant,
        onboarding_completed=biz_settings.onboarding_completed,
    )


@router.post("/logout", response_model=AuthMessageResponse)
async def logout(response: Response) -> AuthMessageResponse:
    clear_auth_cookie(response)
    return AuthMessageResponse(ok=True, message="Logged out")


@router.get("/me", response_model=AuthMeResponse)
async def me(
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AuthMeResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "Session user not found.", status_code=401)
    biz_settings = await get_settings_for(session, tenant.id)
    return _build_auth_response(
        user=user,
        tenant=tenant,
        onboarding_completed=biz_settings.onboarding_completed,
    )


@router.post("/forgot-password", response_model=AuthMessageResponse)
async def forgot_password(body: ForgotPasswordRequest) -> AuthMessageResponse:
    email = body.email.strip().lower()
    if is_auth0_configured():
        await auth0_forgot_password(email=email)
    return AuthMessageResponse(
        ok=True,
        message="If an account exists for that email, password reset instructions have been sent.",
    )


@router.get("/oauth/callback")
async def oauth_callback(
    code: str,
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    if not is_auth0_configured():
        raise AppError("auth0_not_configured", "Auth0 is not configured.", status_code=503)

    callback_url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/api/v1/auth/oauth/callback"
    userinfo = await auth0_exchange_code(code=code, redirect_uri=callback_url)
    email = str(userinfo.get("email", "")).strip().lower()
    full_name = str(userinfo.get("name") or email.split("@")[0])
    if not email:
        raise AppError("oauth_failed", "Auth0 profile did not include an email.", status_code=400)

    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        tenant = Tenant(name=f"{full_name} Workspace")
        session.add(tenant)
        await session.flush()
        user = User(
            tenant_id=tenant.id,
            email=email,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            full_name=full_name,
            role="owner",
        )
        session.add(user)
        await session.flush()
        biz_settings = await get_settings_for(session, tenant.id)
        biz_settings.company_name = tenant.name
        await session.commit()

    suspended_at = await session.scalar(select(Tenant.suspended_at).where(Tenant.id == user.tenant_id))
    if user.banned_at is not None or suspended_at is not None:
        raise blocked_error(banned=user.banned_at is not None)
    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role=user.role)
    origin = settings.FRONTEND_ORIGIN.rstrip("/")
    if user.role in ("super_admin", "platform_admin"):
        redirect_target = f"{origin}/admin"
    else:
        biz_settings = await get_settings_for(session, user.tenant_id)
        redirect_target = (
            f"{origin}/dashboard" if biz_settings.onboarding_completed else f"{origin}/onboarding"
        )
    resp = RedirectResponse(url=redirect_target, status_code=302)
    set_auth_cookie(resp, token)
    return resp


@router.get("/oauth/{provider}")
async def oauth_start(provider: str) -> RedirectResponse:
    connection = OAUTH_CONNECTIONS.get(provider.lower())
    if not connection:
        raise AppError("unsupported_provider", f"Unsupported provider: {provider}", status_code=400)
    if not is_auth0_configured():
        raise AppError(
            "auth0_not_configured",
            "Auth0 credentials are not configured in .env yet.",
            status_code=503,
        )
    callback_url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/api/v1/auth/oauth/callback"
    params = urlencode(
        {
            "response_type": "code",
            "client_id": settings.AUTH0_CLIENT_ID,
            "redirect_uri": callback_url,
            "scope": "openid profile email",
            "connection": connection,
        }
    )
    return RedirectResponse(url=f"https://{settings.AUTH0_DOMAIN}/authorize?{params}", status_code=302)


@router.get("/security", response_model=SecurityStatusResponse)
async def security_status(
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SecurityStatusResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    return SecurityStatusResponse(
        auth0_enabled=is_auth0_configured(),
        email=user.email,
        mfa_enabled=bool(user.mfa_enabled or is_auth0_configured()),
        passkeys_enabled=is_auth0_configured(),
    )


@router.post("/security/reset-password", response_model=AuthMessageResponse)
async def security_reset_password(
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AuthMessageResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    if is_auth0_configured():
        await auth0_forgot_password(email=user.email)
    return AuthMessageResponse(
        ok=True,
        message=f"Password reset email triggered for {user.email}.",
    )


@router.post("/security/change-password", response_model=AuthMessageResponse)
async def security_change_password(
    body: ChangePasswordRequest,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AuthMessageResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    if not verify_password(body.current_password, user.password_hash):
        raise AppError("invalid_password", "Current password is incorrect.", status_code=400)
    if body.new_password.lower() == user.email.lower():
        raise AppError("weak_password", "New password must not match your email address.", status_code=400)
    if user.role in ADMIN_ROLES and len(body.new_password) < 12:
        raise AppError("weak_password", "Admin passwords must be at least 12 characters.", status_code=400)
    user.password_hash = hash_password(body.new_password)
    await session.commit()
    return AuthMessageResponse(ok=True, message="Password updated successfully.")


@router.post("/security/mfa", response_model=SecurityStatusResponse)
async def security_toggle_mfa(
    body: ToggleMfaRequest,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SecurityStatusResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    user.mfa_enabled = body.enabled
    await session.commit()
    return SecurityStatusResponse(
        auth0_enabled=is_auth0_configured(),
        email=user.email,
        mfa_enabled=bool(user.mfa_enabled or is_auth0_configured()),
        passkeys_enabled=is_auth0_configured(),
    )


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    return _build_profile_response(user=user, tenant=tenant)


@router.patch("/profile", response_model=ProfileResponse)
async def update_profile(
    body: ProfileUpdateRequest,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "User not found.", status_code=401)

    if body.email is not None:
        next_email = body.email.strip().lower()
        if next_email != user.email:
            taken = (await session.execute(select(User).where(User.email == next_email))).scalar_one_or_none()
            if taken is not None:
                raise AppError("email_taken", "An account with this email already exists.", status_code=409)
            user.email = next_email

    if body.first_name is not None or body.last_name is not None:
        cur_first, cur_last = _split_name(user)
        next_first = body.first_name.strip() if body.first_name is not None else cur_first
        next_last = body.last_name.strip() if body.last_name is not None else cur_last
        user.first_name = next_first
        user.last_name = next_last
        composed = f"{next_first} {next_last}".strip()
        if composed:
            user.full_name = composed

    if body.phone is not None:
        user.phone = body.phone.strip()

    await session.commit()
    await session.refresh(user)
    return _build_profile_response(user=user, tenant=tenant)


_AVATAR_CONTENT_TYPES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
_MAX_AVATAR_BYTES = 2 * 1024 * 1024


@router.post("/profile/avatar", response_model=ProfileResponse)
async def upload_profile_avatar(
    file: UploadFile = File(...),
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "User not found.", status_code=401)

    ext = _AVATAR_CONTENT_TYPES.get((file.content_type or "").lower())
    if not ext:
        raise AppError("invalid_file", "Avatar must be PNG, JPEG, WEBP, or GIF.", status_code=400)

    raw = await file.read(_MAX_AVATAR_BYTES + 1)
    if len(raw) > _MAX_AVATAR_BYTES:
        raise AppError("file_too_large", "Avatar image must be 2 MB or smaller.", status_code=400)

    avatars_dir = Path(settings.UPLOAD_DIR) / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)
    for old in avatars_dir.glob(f"{user.id}.*"):
        old.unlink(missing_ok=True)
    target = avatars_dir / f"{user.id}{ext}"
    target.write_bytes(raw)

    user.avatar_url = f"/api/v1/auth/profile/avatar/{user.id}?v={int(datetime.now(UTC).timestamp())}"
    await session.commit()
    await session.refresh(user)
    return _build_profile_response(user=user, tenant=tenant)


@router.get("/profile/avatar/{user_id}")
async def get_profile_avatar(user_id: uuid.UUID) -> FileResponse:
    avatars_dir = Path(settings.UPLOAD_DIR) / "avatars"
    for candidate in avatars_dir.glob(f"{user_id}.*"):
        return FileResponse(candidate)
    raise AppError("not_found", "Avatar not found.", status_code=404)


@router.delete("/profile/avatar", response_model=ProfileResponse)
async def delete_profile_avatar(
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "User not found.", status_code=401)

    avatars_dir = Path(settings.UPLOAD_DIR) / "avatars"
    for old in avatars_dir.glob(f"{user.id}.*"):
        old.unlink(missing_ok=True)
    user.avatar_url = None
    await session.commit()
    await session.refresh(user)
    return _build_profile_response(user=user, tenant=tenant)


@router.post("/profile/email-connections", response_model=ProfileResponse)
async def connect_email_account(
    body: ConnectEmailRequest,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "User not found.", status_code=401)

    existing = [item for item in (user.connected_emails or []) if item.get("provider") != body.provider]
    existing.append(
        {
            "provider": body.provider,
            "email": body.email.strip().lower(),
            "status": "connected",
            "connected_at": datetime.now(UTC).isoformat(),
        }
    )
    user.connected_emails = existing
    await session.commit()
    await session.refresh(user)
    return _build_profile_response(user=user, tenant=tenant)


@router.delete("/profile/email-connections/{provider}", response_model=ProfileResponse)
async def disconnect_email_account(
    provider: str,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    tenant = (
        await session.execute(select(Tenant).where(Tenant.id == current.tenant_id))
    ).scalar_one_or_none()
    if user is None or tenant is None:
        raise AppError("unauthorized", "User not found.", status_code=401)

    user.connected_emails = [
        item for item in (user.connected_emails or []) if item.get("provider") != provider
    ]
    await session.commit()
    await session.refresh(user)
    return _build_profile_response(user=user, tenant=tenant)


def _parse_device_name(ua: str) -> str:
    lower = ua.lower()
    browser = "Browser"
    if "edg/" in lower:
        browser = "Microsoft Edge"
    elif "chrome/" in lower and "safari/" in lower:
        browser = "Google Chrome"
    elif "firefox/" in lower:
        browser = "Firefox"
    elif "safari/" in lower:
        browser = "Safari"
    elif "curl" in lower or "powershell" in lower:
        browser = "API Client"

    os_name = ""
    if "windows" in lower:
        os_name = "Windows"
    elif "mac os" in lower or "macintosh" in lower:
        os_name = "macOS"
    elif "android" in lower:
        os_name = "Android"
    elif "iphone" in lower or "ipad" in lower:
        os_name = "iOS"
    elif "linux" in lower:
        os_name = "Linux"
    return f"{browser} on {os_name}" if os_name else browser


async def _record_device(session: AsyncSession, user_id: uuid.UUID, request: Request) -> None:
    ua = (request.headers.get("user-agent") or "")[:300]
    ip = (
        (request.headers.get("x-forwarded-for") or (request.client.host if request.client else ""))
        .split(",")[0]
        .strip()
    )
    existing = (
        await session.execute(
            select(UserDevice).where(
                UserDevice.user_id == user_id,
                UserDevice.user_agent == ua,
                UserDevice.ip_address == ip,
            )
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if existing is not None:
        existing.last_seen_at = now
        return
    session.add(
        UserDevice(
            user_id=user_id,
            device_name=_parse_device_name(ua),
            user_agent=ua,
            ip_address=ip,
            last_seen_at=now,
        )
    )


@router.get("/devices", response_model=list[UserDeviceOut])
async def list_devices(
    request: Request,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[UserDeviceOut]:
    ua = (request.headers.get("user-agent") or "")[:300]
    ip = (
        (request.headers.get("x-forwarded-for") or (request.client.host if request.client else ""))
        .split(",")[0]
        .strip()
    )
    rows = (
        (
            await session.execute(
                select(UserDevice)
                .where(UserDevice.user_id == current.user_id)
                .order_by(UserDevice.last_seen_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        await _record_device(session, current.user_id, request)
        await session.commit()
        rows = (
            (
                await session.execute(
                    select(UserDevice)
                    .where(UserDevice.user_id == current.user_id)
                    .order_by(UserDevice.last_seen_at.desc())
                )
            )
            .scalars()
            .all()
        )
    return [
        UserDeviceOut(
            id=d.id,
            device_name=d.device_name,
            user_agent=d.user_agent,
            ip_address=d.ip_address or "127.0.0.1",
            last_seen_at=d.last_seen_at.isoformat(),
            created_at=d.created_at.isoformat(),
            is_current=(d.user_agent == ua and d.ip_address == ip),
        )
        for d in rows
    ]


@router.delete("/devices/{device_id}", response_model=AuthMessageResponse)
async def revoke_device(
    device_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AuthMessageResponse:
    device = (
        await session.execute(
            select(UserDevice).where(UserDevice.id == device_id, UserDevice.user_id == current.user_id)
        )
    ).scalar_one_or_none()
    if device is None:
        raise AppError("not_found", "Device not found.", status_code=404)
    await session.delete(device)
    await session.commit()
    return AuthMessageResponse(ok=True, message="Device removed.")


async def _ensure_customer_membership(session: AsyncSession, user: User) -> None:
    if user.role in ADMIN_ROLES:
        raise AppError("forbidden", "Workspaces are only available for customer accounts.", status_code=403)
    existing = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == user.id,
                WorkspaceMembership.tenant_id == user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(
            WorkspaceMembership(
                user_id=user.id,
                tenant_id=user.tenant_id,
                role="owner" if user.role == "owner" else "member",
            )
        )
        await session.flush()


@router.get("/workspaces", response_model=list[WorkspaceOut])
async def list_workspaces(
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[WorkspaceOut]:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    await _ensure_customer_membership(session, user)
    await session.commit()

    rows = (
        await session.execute(
            select(WorkspaceMembership, Tenant)
            .join(Tenant, Tenant.id == WorkspaceMembership.tenant_id)
            .where(WorkspaceMembership.user_id == user.id)
            .order_by(Tenant.created_at.asc())
        )
    ).all()

    out: list[WorkspaceOut] = []
    for membership, tenant in rows:
        count = await session.scalar(
            select(func.count(WorkspaceMembership.id)).where(WorkspaceMembership.tenant_id == tenant.id)
        )
        out.append(
            WorkspaceOut(
                id=tenant.id,
                name=tenant.name,
                role=membership.role,
                is_current=(tenant.id == current.tenant_id),
                plan_name="Starter",
                member_count=int(count or 1),
                created_at=tenant.created_at.isoformat(),
            )
        )
    return out


@router.post("/workspaces", response_model=WorkspaceOut)
async def create_workspace(
    body: WorkspaceCreateRequest,
    response: Response,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkspaceOut:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    await _ensure_customer_membership(session, user)

    tenant = Tenant(name=body.name.strip())
    session.add(tenant)
    await session.flush()
    session.add(WorkspaceMembership(user_id=user.id, tenant_id=tenant.id, role="owner"))
    biz_settings = await get_settings_for(session, tenant.id)
    biz_settings.company_name = tenant.name
    user.tenant_id = tenant.id
    user.role = "owner"
    await session.commit()
    await session.refresh(tenant)

    token = create_access_token(user_id=user.id, tenant_id=tenant.id, role=user.role)
    set_auth_cookie(response, token)
    return WorkspaceOut(
        id=tenant.id,
        name=tenant.name,
        role="owner",
        is_current=True,
        plan_name="Starter",
        member_count=1,
        created_at=tenant.created_at.isoformat(),
    )


@router.patch("/workspaces/{tenant_id}", response_model=WorkspaceOut)
async def update_workspace(
    tenant_id: uuid.UUID,
    body: WorkspaceUpdateRequest,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkspaceOut:
    membership = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == current.user_id,
                WorkspaceMembership.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None or membership.role != "owner":
        raise AppError("forbidden", "Only workspace owners can rename a workspace.", status_code=403)

    tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if tenant is None:
        raise AppError("not_found", "Workspace not found.", status_code=404)

    next_name = body.name.strip()
    tenant.name = next_name
    biz_settings = await get_settings_for(session, tenant.id)
    biz_settings.company_name = next_name
    await session.commit()
    await session.refresh(tenant)

    count = await session.scalar(
        select(func.count(WorkspaceMembership.id)).where(WorkspaceMembership.tenant_id == tenant.id)
    )
    return WorkspaceOut(
        id=tenant.id,
        name=tenant.name,
        role=membership.role,
        is_current=(tenant.id == current.tenant_id),
        plan_name="Starter",
        member_count=int(count or 1),
        created_at=tenant.created_at.isoformat(),
    )


@router.post("/workspaces/{tenant_id}/switch", response_model=AuthMeResponse)
async def switch_workspace(
    tenant_id: uuid.UUID,
    response: Response,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AuthMeResponse:
    user = (await session.execute(select(User).where(User.id == current.user_id))).scalar_one_or_none()
    if user is None:
        raise AppError("unauthorized", "User not found.", status_code=401)
    await _ensure_customer_membership(session, user)

    membership = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == user.id,
                WorkspaceMembership.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise AppError("forbidden", "You do not belong to this workspace.", status_code=403)

    tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
    if tenant.suspended_at is not None:
        raise blocked_error(banned=False)

    user.tenant_id = tenant.id
    user.role = membership.role
    biz_settings = await get_settings_for(session, tenant.id)
    await session.commit()

    token = create_access_token(user_id=user.id, tenant_id=tenant.id, role=user.role)
    set_auth_cookie(response, token)
    return _build_auth_response(
        user=user,
        tenant=tenant,
        onboarding_completed=biz_settings.onboarding_completed,
    )


@router.get("/workspaces/{tenant_id}/members", response_model=list[WorkspaceMemberOut])
async def list_workspace_members(
    tenant_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[WorkspaceMemberOut]:
    membership = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == current.user_id,
                WorkspaceMembership.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise AppError("forbidden", "You do not belong to this workspace.", status_code=403)

    rows = (
        await session.execute(
            select(WorkspaceMembership, User)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(WorkspaceMembership.tenant_id == tenant_id)
            .order_by(WorkspaceMembership.created_at.asc())
        )
    ).all()
    return [
        WorkspaceMemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=m.role) for m, u in rows
    ]


@router.post("/workspaces/{tenant_id}/members", response_model=WorkspaceMemberOut)
async def add_workspace_member(
    tenant_id: uuid.UUID,
    body: WorkspaceMemberAddRequest,
    current: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkspaceMemberOut:
    requester = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == current.user_id,
                WorkspaceMembership.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if requester is None or requester.role != "owner":
        raise AppError("forbidden", "Only workspace owners can add team members.", status_code=403)

    email = body.email.strip().lower()
    target = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if target is None:
        target = User(
            tenant_id=tenant_id,
            email=email,
            password_hash=hash_password(body.password or secrets.token_urlsafe(12)),
            full_name=body.full_name.strip(),
            role=body.role,
        )
        session.add(target)
        await session.flush()
    elif target.role in ADMIN_ROLES:
        raise AppError(
            "forbidden", "Platform admin accounts cannot be added to customer workspaces.", status_code=403
        )

    existing = (
        await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == target.id,
                WorkspaceMembership.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.role = body.role
    else:
        session.add(WorkspaceMembership(user_id=target.id, tenant_id=tenant_id, role=body.role))
    await session.commit()
    return WorkspaceMemberOut(
        user_id=target.id, email=target.email, full_name=target.full_name, role=body.role
    )
