"""Manage staff accounts:

  python -m app.accounts add asha --name "Asha Devi" --role staff
  python -m app.accounts password asha
  python -m app.accounts remove asha
  python -m app.accounts list
"""
import argparse
import os
import sys
from getpass import getpass

from dotenv import load_dotenv

from .auth import ROLES, Accounts
from .config import now_ist
from .db import Database


def ask_password() -> str:
    first = getpass("Password (at least 10 characters): ")
    if first != getpass("Same password again: "):
        raise ValueError("The two passwords are different.")
    return first


def main(argv=None, password=ask_password):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = p.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add")
    add.add_argument("username")
    add.add_argument("--name", required=True, help="shown on approvals")
    add.add_argument("--role", required=True, choices=ROLES)
    for name in ("password", "remove"):
        commands.add_parser(name).add_argument("username")
    commands.add_parser("list")
    a = p.parse_args(argv)
    db = Database(os.environ.get("DB_PATH") or "demo.db")
    accounts = Accounts(db, now_ist)
    try:
        if a.command == "add":
            accounts.add(a.username, a.name, a.role, password())
        elif a.command == "password":
            accounts.set_password(a.username, password())
        elif a.command == "remove":
            accounts.remove(a.username)
        else:
            for row in db.all("SELECT * FROM staff ORDER BY username"):
                print(f"{row['username']}: {row['name']}, {row['role']}")
            return
    except ValueError as error:
        sys.exit(str(error))
    print("Done.")


if __name__ == "__main__":
    load_dotenv()
    main()
