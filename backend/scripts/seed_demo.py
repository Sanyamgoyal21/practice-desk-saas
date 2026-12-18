"""Create the demo tenants and push the sample fixtures through the REAL pipeline.

    DEMO_PASSWORD=... python -m scripts.seed_demo [--fixtures ../fixtures] [--no-process]

* Password comes only from DEMO_PASSWORD (environment variable or the git-ignored .env; never committed, min 10 chars).
* Users get ordinary roles and memberships — there is no authorization bypass for demo accounts.
* Documents are uploaded through the same intake service as the API and processed by the worker;
  nothing (no extraction, chunk or answer) is pre-computed or inserted directly.
* Idempotent: existing firms/users/clients are reused and duplicate uploads are de-duplicated by hash.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.logging_setup import configure_logging  # noqa: E402
from app.migrate import upgrade_db  # noqa: E402
from app.models import Client, ClientMembership, Document, Firm, FirmMembership, User  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services.documents import UploadRejected, intake  # noqa: E402

FIRMS = {
    "Alder & Co (Demo Firm A)": {
        "users": [
            ("owner@firm-a.example", "Avery Owner", "owner", []),
            ("admin@firm-a.example", "Blake Admin", "admin", []),
            ("accountant@firm-a.example", "Casey Accountant", "accountant", ["Juniper Transit", "Intake Lab (OCR & recovery)"]),
            ("accountant2@firm-a.example", "Devon Accountant", "accountant", ["Meridian Venue Works"]),
            ("unassigned@firm-a.example", "Emery Unassigned", "accountant", []),
            ("client.juniper@firm-a.example", "Finley (Juniper client user)", "client_user", ["Juniper Transit"]),
            ("client.meridian@firm-a.example", "Harper (Meridian client user)", "client_user", ["Meridian Venue Works"]),
        ],
        "clients": {
            "Juniper Transit": "01_Juniper_Transit",
            "Meridian Venue Works": "02_Meridian_Venue_Works",
            "Intake Lab (OCR & recovery)": "04_OCR_And_Recovery",
        },
    },
    "Birch Partners (Demo Firm B)": {
        "users": [
            ("owner@firm-b.example", "Jordan Owner", "owner", []),
            ("accountant@firm-b.example", "Kai Accountant", "accountant", ["Cedar Fulfilment"]),
            ("client.cedar@firm-b.example", "Logan (Cedar client user)", "client_user", ["Cedar Fulfilment"]),
        ],
        "clients": {"Cedar Fulfilment": "03_Cedar_Fulfilment"},
    },
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures", default=str(Path(__file__).resolve().parents[2] / "fixtures"))
    ap.add_argument("--no-process", action="store_true", help="only queue jobs; let the worker service process them")
    args = ap.parse_args()
    password = os.environ.get("DEMO_PASSWORD", "") or get_settings().demo_password  # env var or git-ignored .env
    if len(password) < 10:
        sys.exit("Set DEMO_PASSWORD (at least 10 characters) in the environment; it is never stored in the repo.")
    configure_logging()
    upgrade_db()
    fixtures = Path(args.fixtures)
    db = SessionLocal()
    try:
        pw_hash = hash_password(password)
        for firm_name, spec in FIRMS.items():
            firm = db.scalar(select(Firm).where(Firm.name == firm_name)) or Firm(name=firm_name)
            db.add(firm)
            db.flush()
            clients = {}
            for cname in spec["clients"]:
                c = db.scalar(select(Client).where(Client.firm_id == firm.id, Client.name == cname))
                if c is None:
                    c = Client(firm_id=firm.id, name=cname, description=f"Demo workspace ({spec['clients'][cname]})")
                    db.add(c)
                    db.flush()
                clients[cname] = c
            for email, name, role, assigned in spec["users"]:
                u = db.scalar(select(User).where(User.email == email))
                if u is None:
                    u = User(email=email, full_name=name, password_hash=pw_hash)
                    db.add(u)
                    db.flush()
                else:
                    u.password_hash = pw_hash  # demo accounts follow DEMO_PASSWORD, so rotating it takes effect
                if not db.scalar(select(FirmMembership).where(FirmMembership.firm_id == firm.id, FirmMembership.user_id == u.id)):
                    db.add(FirmMembership(firm_id=firm.id, user_id=u.id, role=role))
                for cname in assigned:
                    cid = clients[cname].id
                    if not db.scalar(select(ClientMembership).where(ClientMembership.client_id == cid, ClientMembership.user_id == u.id)):
                        db.add(ClientMembership(firm_id=firm.id, client_id=cid, user_id=u.id))
            db.commit()
            owner = db.scalar(select(User).where(User.email == spec["users"][0][0]))
            for cname, folder in spec["clients"].items():
                d = fixtures / folder
                if not d.exists():
                    print(f"  ! fixture folder missing: {d}")
                    continue
                for f in sorted(p for p in d.iterdir() if p.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg")):
                    data = f.read_bytes()
                    # Already seeded: skip quietly, so restarts don't log a "duplicate upload" each time.
                    if db.scalar(select(Document.id).where(Document.client_id == clients[cname].id,
                                                           Document.sha256 == hashlib.sha256(data).hexdigest())):
                        continue
                    try:
                        res = intake(db, client=clients[cname], user_id=owner.id, filename=f.name, data=data)
                        print(f"  {firm_name} / {cname}: {f.name} -> {res.document.status}{' (duplicate)' if res.duplicate else ''}")
                    except UploadRejected as e:
                        print(f"  {firm_name} / {cname}: {f.name} rejected: {e.code}")
    finally:
        db.close()
    if not args.no_process:
        from app.worker.runner import drain

        n = drain("seed", wait_for_scheduled=True, timeout=3600)
        print(f"processed {n} job(s)")
    print("Demo accounts use the DEMO_PASSWORD you provided. See README 'Demo accounts'.")


if __name__ == "__main__":
    main()
