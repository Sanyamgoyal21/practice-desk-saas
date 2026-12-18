"""Test harness: a throw-away database + data dir, the real FastAPI app, the real worker and pipeline.

Environment is configured BEFORE the app is imported (settings are cached). The schema is created with
the real Alembic migration, so the migration itself is exercised by every test run."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
FIXTURES = BACKEND.parent / "fixtures"
TMP = Path(tempfile.mkdtemp(prefix="pd-test-"))
os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=f"sqlite:///{TMP.as_posix()}/test.db",
    DIRECT_URL="",  # never let a developer's .env point test migrations at a real database
    SARVAM_API_KEY="",
    ANTHROPIC_API_KEY="",
    DATA_DIR=str(TMP / "data"),
    JWT_SECRET="test-only-secret-" + uuid.uuid4().hex,
    ENABLE_FAULT_INJECTION="true",
    JOB_BACKOFF_BASE_SECONDS="0.05",
    LLM_PROVIDER="extractive",
    RUN_WORKER_IN_API="false",
)
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402

from app.migrate import upgrade_db  # noqa: E402

upgrade_db()

from app.main import app  # noqa: E402
from app.worker.runner import drain  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    from app import db

    db.engine.dispose()
    shutil.rmtree(TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def api() -> TestClient:
    with TestClient(app) as c:
        yield c


def uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class Firm:
    """Creates a firm through the public API (self-serve owner + invitations)."""

    def __init__(self, api: TestClient, name: str | None = None):
        self.api = api
        self.name = name or uniq("Firm")
        self.owner_email = f"{uniq('owner')}@test.example"
        r = api.post("/api/auth/register", json={"email": self.owner_email, "password": "pw-" + uuid.uuid4().hex,
                                                 "full_name": "Owner", "firm_name": self.name})
        assert r.status_code == 201, r.text
        self.owner = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self.firm_id = r.json()["active_firm"]["id"]

    def client(self, name: str | None = None) -> str:
        r = self.api.post("/api/clients", json={"name": name or uniq("Client")}, headers=self.owner)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def user(self, role: str, client_ids: list[str] | None = None) -> dict:
        email = f"{uniq(role)}@test.example"
        r = self.api.post("/api/firms/invitations", json={"email": email, "role": role, "client_ids": client_ids or []},
                          headers=self.owner)
        assert r.status_code == 201, r.text
        token = r.json()["invite_token"]
        r = self.api.post("/api/auth/register", json={"email": email, "password": "pw-" + uuid.uuid4().hex,
                                                      "full_name": role, "invite_token": token})
        assert r.status_code == 201, r.text
        assert r.json()["active_firm"]["id"] == self.firm_id
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def upload(self, client_id: str, *paths: Path, headers: dict | None = None, simulate: str | None = None,
               raw: list[tuple[str, bytes]] | None = None):
        files = [("files", (p.name, p.read_bytes())) for p in paths] + [("files", f) for f in (raw or [])]
        data = {"simulate": simulate} if simulate else None
        r = self.api.post(f"/api/clients/{client_id}/documents", files=files, data=data, headers=headers or self.owner)
        assert r.status_code == 202, r.text
        return r.json()["results"]

    def documents(self, client_id: str) -> list[dict]:
        r = self.api.get(f"/api/clients/{client_id}/documents", headers=self.owner)
        assert r.status_code == 200
        return r.json()

    def ask(self, client_id: str, question: str, headers: dict | None = None, **kw) -> dict:
        r = self.api.post(f"/api/clients/{client_id}/chat", json={"question": question, **kw}, headers=headers or self.owner)
        assert r.status_code == 200, r.text
        return r.json()


def process_all() -> int:
    return drain("pytest", wait_for_scheduled=True, timeout=1800)


@pytest.fixture(scope="session")
def processed(api):
    """One firm with the sample workspaces, processed once by the real worker (shared by slow tests)."""
    f = Firm(api, "Sample Firm")
    clients = {}
    for folder in ["01_Juniper_Transit", "02_Meridian_Venue_Works", "03_Cedar_Fulfilment"]:
        cid = f.client(folder)
        clients[folder] = cid
        f.upload(cid, *sorted((FIXTURES / folder).glob("*.pdf")))
    lab = f.client("04_OCR_And_Recovery")
    clients["04"] = lab
    f.upload(lab, FIXTURES / "04_OCR_And_Recovery" / "01_text_invoice.pdf", FIXTURES / "04_OCR_And_Recovery" / "03_scanned_invoice.png")
    process_all()
    return f, clients
