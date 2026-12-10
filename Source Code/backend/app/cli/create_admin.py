"""Create (or reset) a NEXUS platform admin login: `platform_admin` or `super_admin`.

    uv run poe create-admin --email admin@example.com --role platform_admin
    uv run poe create-admin --email root@example.com --role super_admin --write-to ../.creds.local
    uv run poe create-admin --email you@company.com --role super_admin --ask-password

On the server (the API image ships `app/`, so the tool runs inside it):

    docker compose -f docker-compose.prod.yml run --rm --no-deps api \
        python -m app.cli.create_admin --email you@company.com --role super_admin --ask-password

Admins live in one "NEXUS Platform" workspace (created on first use), never in a customer's workspace.
Without --ask-password the password is random: printed once, or appended to the --write-to file
(keep it out of git). --ask-password asks for your own password twice (hidden, never printed or saved
in plain text).
Running it again for the same email sets a new password and role.
"""

import argparse
import asyncio
import getpass
from pathlib import Path

from app.db import SessionLocal
from app.models.tenants import ADMIN_ROLES
from app.services import admins
from app.services.admins import MIN_PASSWORD_LENGTH


def check_password(password: str, email: str) -> None:
    """Refuse passwords that are too weak for an admin account (raises SystemExit with the reason)."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if password.strip() != password:
        raise SystemExit("Password must not start or end with a space.")
    if password.lower() == email.lower():
        raise SystemExit("Password must not be the email address.")


def ask_password(email: str) -> str:
    first = getpass.getpass(f"New password for {email}: ")
    check_password(first, email)
    if getpass.getpass("Repeat the password: ") != first:
        raise SystemExit("The passwords do not match; nothing was changed.")
    return first


async def create_admin(email: str, role: str, full_name: str, password: str | None = None) -> str:
    """Create or update the admin; returns the password (a new random one unless `password` is given)."""
    password = password or admins.temporary_password()
    async with SessionLocal() as session:
        try:
            await admins.upsert_admin(session, email=email, role=role, full_name=full_name, password=password)
        except admins.CustomerEmailError:
            raise SystemExit(f"{email} is a customer account; use another email for an admin.") from None
        await session.commit()
    return password


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", required=True, choices=ADMIN_ROLES)
    parser.add_argument("--name", default="", help="full name (default: from the role)")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--ask-password", action="store_true", help="type your own password (hidden prompt)")
    how.add_argument("--write-to", type=Path, help="append the random login to this file, not the screen")
    args = parser.parse_args(argv)
    email = args.email.strip().lower()
    name = args.name or ("Super Admin" if args.role == "super_admin" else "Platform Admin")
    if args.ask_password:
        asyncio.run(create_admin(email, args.role, name, ask_password(email)))
        print(f"{args.role} {email} ready (password set; it is stored only as a hash)")
        return
    password = asyncio.run(create_admin(email, args.role, name))
    if args.write_to:
        with args.write_to.open("a", encoding="utf-8") as fh:
            fh.write(f"\n# {name} ({args.role})\n")
            fh.write(f"{args.role}_email={email}\n{args.role}_password={password}\n")
        print(f"{args.role} {email} ready; password written to {args.write_to}")
    else:
        print(f"{args.role} {email} ready\n  password  {password}")


if __name__ == "__main__":
    main()
