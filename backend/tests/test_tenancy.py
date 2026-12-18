"""Test 9 (cross-firm isolation), Test 10 (client-level access) and related authorization checks."""
from __future__ import annotations

from conftest import FIXTURES, Firm, uniq

PNG = FIXTURES / "04_OCR_And_Recovery" / "03_scanned_invoice.png"


def test_09_cross_firm_isolation(api):
    a, b = Firm(api), Firm(api)
    ca, cb = a.client(), b.client()
    doc_b = b.upload(cb, PNG)[0]["document_id"]
    doc_a = a.upload(ca, PNG)[0]["document_id"]  # same bytes in another firm → a separate, independent record
    assert doc_a != doc_b

    # Firm A cannot see, read, upload into, chat over or export Firm B's data — and vice versa.
    for me, other_client, other_doc in ((a, cb, doc_b), (b, ca, doc_a)):
        h = me.owner
        assert all(c["id"] != other_client for c in api.get("/api/clients", headers=h).json())
        assert api.get(f"/api/clients/{other_client}", headers=h).status_code == 404
        assert api.get(f"/api/clients/{other_client}/documents", headers=h).status_code == 404
        assert api.get(f"/api/documents/{other_doc}", headers=h).status_code == 404
        assert api.get(f"/api/documents/{other_doc}/original", headers=h).status_code == 404
        assert api.get(f"/api/documents/{other_doc}/extraction", headers=h).status_code == 404
        assert api.get(f"/api/documents/{other_doc}/export", headers=h).status_code == 404
        assert api.post(f"/api/clients/{other_client}/chat", json={"question": "total?"}, headers=h).status_code == 404
        assert api.post(f"/api/clients/{other_client}/search", json={"query": "total"}, headers=h).status_code == 404
        r = api.post(f"/api/clients/{other_client}/documents", files=[("files", ("x.png", PNG.read_bytes()))], headers=h)
        assert r.status_code == 404
        assert api.delete(f"/api/documents/{other_doc}", headers=h).status_code == 404
    # Restricting chat to another firm's document id is rejected too.
    r = api.post(f"/api/clients/{ca}/chat", json={"question": "total?", "document_ids": [doc_b]}, headers=a.owner)
    assert r.status_code == 404


def test_09b_signup_never_joins_existing_firm(api):
    a = Firm(api)
    # Registering with the same firm name creates a NEW, separate firm.
    r = api.post("/api/auth/register", json={"email": f"{uniq('x')}@test.example", "password": "pw-123456789",
                                             "full_name": "X", "firm_name": a.name})
    assert r.status_code == 201
    assert r.json()["active_firm"]["id"] != a.firm_id
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert api.get("/api/clients", headers=h).json() == []


def test_09c_invitation_bound_to_email(api):
    a = Firm(api)
    r = api.post("/api/firms/invitations", json={"email": f"{uniq('inv')}@test.example", "role": "accountant"}, headers=a.owner)
    token = r.json()["invite_token"]
    r = api.post("/api/auth/register", json={"email": f"{uniq('thief')}@test.example", "password": "pw-123456789",
                                             "full_name": "T", "invite_token": token})
    assert r.status_code == 403


def test_09d_forged_or_foreign_tokens_rejected(api):
    a, b = Firm(api), Firm(api)
    # A token signed with another key is rejected.
    import jwt

    forged = jwt.encode({"sub": "x", "fid": a.firm_id, "typ": "access"}, "not-the-server-secret-but-long-enough-0123456789", algorithm="HS256")
    assert api.get("/api/clients", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    # Switching to a firm you are not a member of is refused.
    assert api.post("/api/auth/switch-firm", json={"firm_id": b.firm_id}, headers=a.owner).status_code in (403, 404)


def test_10_client_level_access(api):
    f = Firm(api)
    c1, c2 = f.client("Client One"), f.client("Client Two")
    assigned = f.user("accountant", [c1])
    unassigned = f.user("accountant", [])
    cu1 = f.user("client_user", [c1])
    doc2 = f.upload(c2, PNG)[0]["document_id"]

    # Assigned accountant can access their client.
    assert api.get(f"/api/clients/{c1}", headers=assigned).status_code == 200
    assert [c["id"] for c in api.get("/api/clients", headers=assigned).json()] == [c1]
    # Unassigned accountant cannot access that client (or any).
    assert api.get(f"/api/clients/{c1}", headers=unassigned).status_code == 403
    assert api.get("/api/clients", headers=unassigned).json() == []
    assert api.post(f"/api/clients/{c1}/chat", json={"question": "x"}, headers=unassigned).status_code == 403
    # Client user cannot access another client, its documents, or chat over it.
    assert api.get(f"/api/clients/{c1}", headers=cu1).status_code == 200
    assert api.get(f"/api/clients/{c2}", headers=cu1).status_code == 403
    assert api.get(f"/api/documents/{doc2}", headers=cu1).status_code == 403
    assert api.post(f"/api/clients/{c2}/chat", json={"question": "x"}, headers=cu1).status_code == 403
    # Accountant assigned to c1 cannot see c2's document either.
    assert api.get(f"/api/documents/{doc2}/original", headers=assigned).status_code == 403
    # Client users cannot upload; accountants cannot create clients or invite.
    r = api.post(f"/api/clients/{c1}/documents", files=[("files", ("x.png", PNG.read_bytes()))], headers=cu1)
    assert r.status_code == 403
    assert api.post("/api/clients", json={"name": "nope"}, headers=assigned).status_code == 403
    assert api.post("/api/firms/invitations", json={"email": "a@test.example"}, headers=assigned).status_code == 403
    # Owner assigns the unassigned accountant → access granted immediately (server-side membership check).
    me = api.get("/api/auth/me", headers=unassigned).json()["user"]["id"]
    assert api.post(f"/api/clients/{c1}/members", json={"user_id": me}, headers=f.owner).status_code == 201
    assert api.get(f"/api/clients/{c1}", headers=unassigned).status_code == 200


def test_10b_conversations_are_private_and_client_scoped(api):
    f = Firm(api)
    c1, c2 = f.client(), f.client()
    acc = f.user("accountant", [c1, c2])
    conv = f.ask(c1, "What is the total?", headers=acc)["conversation_id"]
    # Another user (even the owner) cannot read it; the same user cannot continue it in another client.
    assert api.get(f"/api/conversations/{conv}", headers=f.owner).status_code == 404
    r = api.post(f"/api/clients/{c2}/chat", json={"question": "x", "conversation_id": conv}, headers=acc)
    assert r.status_code == 404
    assert api.get(f"/api/conversations/{conv}", headers=acc).status_code == 200
