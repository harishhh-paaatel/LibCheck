"""Create the first admin. This is the ONLY way to make one from nothing; no API route can.

    python -m app.cli.create_admin --email admin@example.com --name "Admin Person"

The password is typed at a hidden prompt (or read from LIBCHECK_ADMIN_PASSWORD for scripts).
"""

import argparse
import getpass
import os
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError

from app.db import Database
from app.errors import AppError
from app.services import users as user_service
from app.settings import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, Settings, get_settings


def create_admin(settings: Settings, email: str, name: str, password: str):
    """Validate the input, then create the admin. Returns the new User."""
    try:
        email = TypeAdapter(EmailStr).validate_python(email).strip().lower()
    except ValidationError as exc:
        raise ValueError("That email address is not valid.") from exc
    if not name.strip():
        raise ValueError("Name must not be blank.")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
        )
    database = Database(settings.database_url, settings.sqlite_busy_timeout_ms)
    try:
        with database.write_session() as db:
            return user_service.create_admin(db, email, name.strip(), password)
    finally:
        database.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the first LibCheck admin account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args(argv)

    password = os.environ.get("LIBCHECK_ADMIN_PASSWORD")
    if password is None:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.", file=sys.stderr)
            return 1
    try:
        user = create_admin(get_settings(), args.email, args.name, password)
    except (ValueError, AppError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Created admin {user.email} (id {user.id}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
