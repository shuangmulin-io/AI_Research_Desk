import datetime
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.main import app
from app.models.entities import (
    CollectionEntity,
    UserEntity,
    UserSessionEntity,
    WorkspaceEntity,
)
from app.services.auth import AuthService, hash_password, validate_username, verify_password
from app.services.rate_limit import rate_limiter


async def _clear_auth_and_demo_tables():
    async with AsyncSessionLocal() as session:
        await session.execute(delete(UserSessionEntity))
        workspaces = (await session.execute(select(WorkspaceEntity))).scalars().all()
        for ws in workspaces:
            await session.delete(ws)
        await session.flush()
        await session.execute(delete(UserEntity))
        await session.commit()


def test_username_special_chars_and_default_sandbox_ttl():
    assert settings.guest_workspace_ttl_hours == 12
    assert validate_username("@dm1n") == "@dm1n"
    assert validate_username("user+test!_01") == "user+test!_01"
    with pytest.raises(ValueError):
        validate_username("bad user")
    with pytest.raises(ValueError):
        validate_username("<script>")


def test_scrypt_password_hashing_and_verification():
    pw = "CorrectHorseBattery99!"
    hashed = hash_password(pw)
    assert hashed.startswith("scrypt$")
    assert verify_password(pw, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False
    assert verify_password(pw, "not-a-valid-hash") is False


@pytest.mark.asyncio
async def test_multiuser_bootstrap_login_cookie_and_logout_revocation():
    await _clear_auth_and_demo_tables()
    settings.auth_mode = "multiuser"
    settings.allow_self_signup = False
    settings.cookie_secure = False
    settings.rate_limit_enabled = False

    client = TestClient(app)

    # Unauthenticated /api/auth/me reports no admin yet
    me_res = client.get("/api/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["authenticated"] is False
    assert me_res.json()["has_admin"] is False

    # First register creates the admin account (Zero-PII: username + password only)
    admin_name = f"admin_{uuid.uuid4().hex[:6]}"
    reg_res = client.post(
        "/api/auth/register",
        json={"username": admin_name, "password": "AdminPassword123!"},
    )
    assert reg_res.status_code == 200
    assert reg_res.json()["user"]["role"] == "admin"
    assert "ard_session" in reg_res.cookies
    set_cookie_header = reg_res.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie_header
    assert "samesite=lax" in set_cookie_header

    # Self-signup disabled once an admin exists
    reg2 = client.post(
        "/api/auth/register",
        json={"username": f"user_{uuid.uuid4().hex[:6]}", "password": "UserPassword123!"},
    )
    assert reg2.status_code == 403

    # Admin can read /api/settings
    assert client.get("/api/settings").status_code == 200

    # Logout revokes session on server and clears cookie
    logout_res = client.post("/api/auth/logout", json={"delete_sandbox": False})
    assert logout_res.status_code == 200
    assert client.get("/api/settings").status_code == 401

    # Re-login works with scrypt verification
    bad_login = client.post(
        "/api/auth/login",
        json={"username": admin_name, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/auth/login",
        json={"username": admin_name, "password": "AdminPassword123!"},
    )
    assert good_login.status_code == 200
    assert client.get("/api/settings").status_code == 200


@pytest.mark.asyncio
async def test_guest_sandbox_isolation_public_demo_readonly_and_admin_rbac():
    await _clear_auth_and_demo_tables()
    settings.auth_mode = "multiuser"
    settings.allow_self_signup = False
    settings.sandbox_access_code = "DEMO2026"
    settings.rate_limit_enabled = False

    admin_client = TestClient(app)
    guest_a = TestClient(app)
    guest_b = TestClient(app)
    anon = TestClient(app)

    # Admin sets up a workspace and toggles it as public read-only showcase
    admin_reg = admin_client.post(
        "/api/auth/register",
        json={"username": f"owner_{uuid.uuid4().hex[:6]}", "password": "OwnerPassword123!"},
    )
    assert admin_reg.status_code == 200

    demo_ws = admin_client.post(
        "/api/workspaces",
        json={"name": "Portfolio Showcase", "description": "Read-only demo"},
    ).json()
    demo_col = admin_client.post(
        "/api/collections",
        json={"workspace_id": demo_ws["id"], "name": "Demo Docs", "description": ""},
    ).json()

    # Before toggling public, anonymous cannot list or read it
    assert anon.get("/api/workspaces").json() == []
    assert anon.get(f"/api/collections?workspace_id={demo_ws['id']}").status_code == 401

    # Admin enables public demo visibility
    vis = admin_client.post(
        f"/api/workspaces/{demo_ws['id']}/demo-visibility",
        json={"is_demo_public": True},
    )
    assert vis.status_code == 200
    assert vis.json()["is_demo_public"] is True

    # Anonymous can READ public demo workspace, collections & documents
    anon_ws = anon.get("/api/workspaces").json()
    assert len(anon_ws) == 1
    assert anon_ws[0]["read_only"] is True
    assert anon.get(f"/api/collections/{demo_col['id']}/documents").status_code == 200
    assert anon.get(f"/api/collections/{demo_col['id']}/runs").status_code == 200

    # Anonymous CANNOT write to public demo or hit admin endpoints
    assert anon.post(
        "/api/collections",
        json={"workspace_id": demo_ws["id"], "name": "Hack"},
    ).status_code == 401
    assert anon.get("/api/settings").status_code == 401
    assert anon.post("/api/reset-data", json={"confirm_phrase": "CONFIRM_PERMANENT_RESET"}).status_code == 401

    # Guest sandbox rejects missing/wrong access code when configured
    assert guest_a.post("/api/auth/guest-sandbox", json={}).status_code == 403
    assert guest_a.post("/api/auth/guest-sandbox", json={"access_code": "WRONG"}).status_code == 403

    # Guest A & Guest B create isolated sandboxes
    ga_res = guest_a.post("/api/auth/guest-sandbox", json={"access_code": "DEMO2026"})
    gb_res = guest_b.post("/api/auth/guest-sandbox", json={"access_code": "DEMO2026"})
    assert ga_res.status_code == 200
    assert gb_res.status_code == 200
    ga_ws_id = ga_res.json()["workspace"]["id"]
    ga_col_id = ga_res.json()["collection"]["id"]
    gb_ws_id = gb_res.json()["workspace"]["id"]

    # Cross-user IDOR is strictly blocked with 403
    assert guest_b.get(f"/api/collections?workspace_id={ga_ws_id}").status_code == 403
    assert guest_b.get(f"/api/collections/{ga_col_id}/documents").status_code == 403
    assert guest_b.post(
        "/api/collections",
        json={"workspace_id": ga_ws_id, "name": "Injected"},
    ).status_code == 403

    # Guests CANNOT write to public demo or access admin routes
    assert guest_a.post(
        "/api/collections",
        json={"workspace_id": demo_ws["id"], "name": "Tamper"},
    ).status_code == 403
    assert guest_a.get("/api/settings").status_code == 403
    assert guest_a.post("/api/settings", json={"app_mode": "offline"}).status_code == 403
    assert guest_a.get("/api/provider/status").status_code == 403
    assert guest_a.get("/api/ollama/status").status_code == 403
    assert guest_a.post("/api/reset-data", json={"confirm_phrase": "CONFIRM_PERMANENT_RESET"}).status_code == 403
    assert guest_a.post(
        f"/api/workspaces/{ga_ws_id}/demo-visibility",
        json={"is_demo_public": True},
    ).status_code == 403

    # Guest A deleting sandbox on logout immediately removes workspace & user
    end_res = guest_a.post("/api/auth/logout", json={"delete_sandbox": True})
    assert end_res.status_code == 200
    assert end_res.json()["deleted_sandbox"] is True
    async with AsyncSessionLocal() as session:
        assert (
            await session.execute(select(WorkspaceEntity).where(WorkspaceEntity.id == ga_ws_id))
        ).scalar_one_or_none() is None
        assert (
            await session.execute(select(CollectionEntity).where(CollectionEntity.id == ga_col_id))
        ).scalar_one_or_none() is None
        # Guest B is unaffected
        assert (
            await session.execute(select(WorkspaceEntity).where(WorkspaceEntity.id == gb_ws_id))
        ).scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_expired_guest_sandbox_auto_purge():
    await _clear_auth_and_demo_tables()
    async with AsyncSessionLocal() as session:
        guest, ws, col = await AuthService.create_guest_sandbox(session)
        guest.expires_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(minutes=5)
        await session.commit()

        purged = await AuthService.purge_expired_guests(session, force=True)
        assert purged == 1

        assert (
            await session.execute(select(UserEntity).where(UserEntity.id == guest.id))
        ).scalar_one_or_none() is None
        assert (
            await session.execute(select(WorkspaceEntity).where(WorkspaceEntity.id == ws.id))
        ).scalar_one_or_none() is None
        assert (
            await session.execute(select(CollectionEntity).where(CollectionEntity.id == col.id))
        ).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_rate_limit_enforced_with_retry_after():
    await _clear_auth_and_demo_tables()
    settings.auth_mode = "multiuser"
    settings.rate_limit_enabled = True
    settings.rate_limit_auth_per_5min = 2
    rate_limiter.reset()

    client = TestClient(app)
    r1 = client.post("/api/auth/login", json={"username": "nobody", "password": "wrongpassword"})
    r2 = client.post("/api/auth/login", json={"username": "nobody", "password": "wrongpassword"})
    r3 = client.post("/api/auth/login", json={"username": "nobody", "password": "wrongpassword"})

    assert r1.status_code == 401
    assert r1.headers.get("X-RateLimit-Limit") == "2"
    assert r1.headers.get("X-RateLimit-Remaining") == "1"
    assert r2.status_code == 401
    assert r2.headers.get("X-RateLimit-Remaining") == "0"
    assert r3.status_code == 429
    assert int(r3.headers.get("Retry-After", "0")) >= 1


def test_fail_closed_auth_mode_and_cookie_samesite_validation():
    from app.core.config import _validated_auth_mode, _validated_cookie_samesite

    assert _validated_auth_mode("") == "local"
    assert _validated_auth_mode("local") == "local"
    assert _validated_auth_mode("MULTIUSER") == "multiuser"
    with pytest.raises(ValueError):
        _validated_auth_mode("multi-user")
    with pytest.raises(ValueError):
        _validated_auth_mode("prod")

    assert _validated_cookie_samesite("none", cookie_secure=True) == "none"
    with pytest.raises(ValueError):
        _validated_cookie_samesite("none", cookie_secure=False)


@pytest.mark.asyncio
async def test_reserved_usernames_blocked_for_non_admin():
    await _clear_auth_and_demo_tables()
    async with AsyncSessionLocal() as session:
        # Admin can still use @dm1n
        admin = await AuthService.register_user(session, "@dm1n", "StrongPass123!", role="admin")
        assert admin.role == "admin"
        for reserved in ("local", "admin", "root", "system", "guest-spoof"):
            with pytest.raises(ValueError):
                await AuthService.register_user(session, reserved, "StrongPass123!", role="user")


def test_rate_limiter_cost_and_bucket_bounds():
    from app.services.rate_limit import RateLimiter

    rl = RateLimiter(max_buckets=3)
    ok, rem, _ = rl.check("k1", limit=5, window_seconds=60, cost=3)
    assert ok is True and rem == 2
    ok2, _, retry = rl.check("k1", limit=5, window_seconds=60, cost=3)
    assert ok2 is False and retry >= 1

    # Hard bucket cap evicts oldest keys
    for i in range(6):
        rl.check(f"b{i}", limit=5, window_seconds=60)
    assert rl.bucket_count() <= 3


@pytest.mark.asyncio
async def test_security_audit_hardening_regressions():
    await _clear_auth_and_demo_tables()
    settings.auth_mode = "multiuser"
    settings.rate_limit_enabled = True
    settings.rate_limit_reindex_per_hour = 1
    settings.rate_limit_auth_per_5min = 20
    settings.allow_guest_web_search = False
    settings.max_active_guests = 5
    rate_limiter.reset()

    admin = TestClient(app)
    guest = TestClient(app)
    anon = TestClient(app)

    # /api/health hides circuit_breakers from unauthenticated callers in multiuser mode
    h_anon = anon.get("/api/health")
    assert h_anon.status_code == 200
    assert h_anon.json()["circuit_breakers"] == {}

    # Register admin & create a public demo workspace
    admin_name = f"adm_{uuid.uuid4().hex[:6]}"
    assert admin.post(
        "/api/auth/register",
        json={"username": admin_name, "password": "AdminPassword123!"},
    ).status_code == 200
    old_cookie = admin.cookies.get("ard_session")

    # Re-login rotates session token and revokes previous token
    assert admin.post(
        "/api/auth/login",
        json={"username": admin_name, "password": "AdminPassword123!"},
    ).status_code == 200
    assert anon.get("/api/settings", headers={"Authorization": f"Bearer {old_cookie}"}).status_code == 401

    demo_ws = admin.post("/api/workspaces", json={"name": "Public Demo"}).json()
    admin.post(f"/api/workspaces/{demo_ws['id']}/demo-visibility", json={"is_demo_public": True})

    # Public demo live SSE stream is blocked for anonymous users
    assert anon.get("/api/research/stream/run_nonexistent").status_code == 401

    # Guest sandbox tests
    g_res = guest.post("/api/auth/guest-sandbox", json={})
    assert g_res.status_code == 200
    g_col_id = g_res.json()["collection"]["id"]

    # Non-admin workspace cap (guest starts with 1; can add 2 more, 4th is 403)
    assert guest.post("/api/workspaces", json={"name": "WS 2"}).status_code == 200
    assert guest.post("/api/workspaces", json={"name": "WS 3"}).status_code == 200
    assert guest.post("/api/workspaces", json={"name": "WS 4"}).status_code == 403

    # Guest live web search blocked when allow_guest_web_search is False
    ws_run = guest.post(
        "/api/research/run",
        json={"collection_id": g_col_id, "question": "test", "enable_web_search": True},
    )
    assert ws_run.status_code == 403

    # /ingest-url rejects embedded user:pass@ credentials
    bad_url = guest.post(
        f"/api/collections/{g_col_id}/ingest-url",
        json={"url": "https://user:secret@example.com/page"},
    )
    assert bad_url.status_code == 400

    # /reindex rate limit enforced (1/hr)
    assert guest.post(f"/api/collections/{g_col_id}/reindex").status_code == 200
    assert guest.post(f"/api/collections/{g_col_id}/reindex").status_code == 429
