"""
Admin recovery CLI — use this instead of deleting the database.

    python -m app.cli reset-password --email admin@gop.pk --password NewPass@123
    python -m app.cli create-admin  --email you@gop.pk   --password NewPass@123
    python -m app.cli list-users
"""
import argparse
import sys

from .database import Base, SessionLocal, engine
from .models import User
from .security import hash_password


def main() -> int:
    ap = argparse.ArgumentParser(prog="app.cli", description="Admin recovery tools")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("create-admin", "reset-password"):
        p = sub.add_parser(name)
        p.add_argument("--email", required=True)
        p.add_argument("--password", required=True)

    sub.add_parser("list-users")

    a = ap.parse_args()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if a.cmd == "list-users":
            users = db.query(User).order_by(User.id).all()
            if not users:
                print("No users. Run: python -m app.cli create-admin --email you@gop.pk --password Secret@123")
            for u in users:
                print(f"  {u.id:>3}  {u.email:<32} {u.role:<8} {'active' if u.is_active else 'disabled'}")
            return 0

        if len(a.password) < 8:
            print("Password must be at least 8 characters.", file=sys.stderr)
            return 1

        email = a.email.lower().strip()
        user = db.query(User).filter(User.email == email).first()

        if a.cmd == "create-admin":
            if user:
                print(f"User {email} already exists — use reset-password instead.", file=sys.stderr)
                return 1
            db.add(User(email=email, full_name="Administrator", role="admin",
                        password_hash=hash_password(a.password)))
            db.commit()
            print(f"Admin created: {email}")
            return 0

        if a.cmd == "reset-password":
            if not user:
                print(f"No user with email {email}. Use create-admin.", file=sys.stderr)
                return 1
            user.password_hash = hash_password(a.password)
            user.is_active = True
            db.commit()
            print(f"Password reset for {email} — you can sign in now.")
            return 0
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
