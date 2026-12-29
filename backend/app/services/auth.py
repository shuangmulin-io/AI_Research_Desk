import asyncio
import base64
import datetime
import hashlib
import hmac
import logging
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.entities import (
    CollectionEntity,
    DocumentEntity,
    ResearchRunEntity,
    UserEntity,
    UserSessionEntity,
    WorkspaceEntity,
)

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "ard_session"
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9@._\-+!$#%^&*~=?]{3,32}$")
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_MAX_N = 2**17
_SCRYPT_MAX_R = 16
_SCRYPT_MAX_P = 4
_MAX_SESSIONS_PER_USER = 10
_RESERVED_NON_ADMIN_USERNAMES = frozenset({"local", "admin", "root", "system", "owner"})
_SCRYPT_SEMAPHORE = asyncio.Semaphore(4)
_PURGE_LOCK = asyncio.Lock()
_PURGE_INTERVAL_SECONDS = 60.0
_last_purge_monotonic = 0.0
_user_task_canceller: Optional[Callable[[str], None]] = None


def set_user_task_canceller(fn: Optional[Callable[[str], None]]) -> None:
    """Registers a callback invoked when a guest user is deleted or purged."""
    global _user_task_canceller
    _user_task_canceller = fn


@dataclass(frozen=True)
class AuthUser:
    id: str
    username: str
    role: str  # "admin" | "user" | "guest"
    is_guest: bool = False
    expires_at: Optional[datetime.datetime] = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


LOCAL_ADMIN_USER = AuthUser(
    id="local-admin",
    username="local",
    role="admin",
    is_guest=False,
    expires_at=None,
)


def _utcnow_naive() -> datetime.datetime:
    """UTC timestamp matching SQLite naive DateTime storage."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def _ensure_naive_utc(dt: Optional[datetime.datetime]) -> Optional[datetime.datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    digest_b64 = base64.b64encode(digest).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${digest_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        parts = stored_hash.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        if (
            n < 1024
            or n > _SCRYPT_MAX_N
            or (n & (n - 1)) != 0
            or r < 1
            or r > _SCRYPT_MAX_R
            or p < 1
            or p > _SCRYPT_MAX_P
        ):
            return False
        salt = base64.b64decode(parts[4].encode("ascii"))
        expected = base64.b64decode(parts[5].encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


_DUMMY_PASSWORD_HASH = hash_password("dummy-timing-pad-not-a-real-password")


async def hash_password_async(password: str) -> str:
    async with _SCRYPT_SEMAPHORE:
        return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, stored_hash: str) -> bool:
    async with _SCRYPT_SEMAPHORE:
        return await asyncio.to_thread(verify_password, password, stored_hash)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def validate_username(username: str) -> str:
    cleaned = (username or "").strip().lower()
    if not _USERNAME_RE.fullmatch(cleaned):
        raise ValueError(
            "Username must be 3-32 characters (letters, numbers, and special characters like @._-+!$#%^&*~, no spaces)."
        )
    return cleaned


def validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise ValueError("Password must be between 8 and 128 characters.")
    return password


def set_session_cookie(response: Response, raw_token: str, max_age_seconds: int) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=max_age_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def extract_session_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        bearer = auth_header[7:].strip()
        if bearer:
            return bearer
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


def extract_all_session_tokens(request: Request) -> list[str]:
    tokens: list[str] = []
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        bearer = auth_header[7:].strip()
        if bearer and bearer not in tokens:
            tokens.append(bearer)
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token and cookie_token.strip() and cookie_token.strip() not in tokens:
        tokens.append(cookie_token.strip())
    return tokens


def _entity_to_auth_user(user: UserEntity) -> AuthUser:
    return AuthUser(
        id=user.id,
        username=user.username,
        role=user.role,
        is_guest=bool(user.is_guest),
        expires_at=_ensure_naive_utc(user.expires_at),
    )


def _delete_document_files_for_workspace(document_ids: list[str]) -> None:
    if not document_ids:
        return
    try:
        uploads_root = settings.uploads_dir.resolve()
        for doc_id in document_ids:
            if not doc_id or "/" in doc_id or "\\" in doc_id or ".." in doc_id:
                continue
            for path in uploads_root.glob(f"{doc_id}_*"):
                try:
                    resolved = path.resolve()
                    resolved.relative_to(uploads_root)
                    if resolved.is_file():
                        resolved.unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass
    except OSError:
        pass


class AuthService:
    @staticmethod
    async def has_any_admin(session: AsyncSession) -> bool:
        res = await session.execute(
            select(func.count(UserEntity.id)).where(UserEntity.role == "admin")
        )
        return (res.scalar() or 0) > 0

    @staticmethod
    async def assign_unowned_workspaces_to_admin(session: AsyncSession, admin_user_id: str) -> int:
        res = await session.execute(
            update(WorkspaceEntity)
            .where(WorkspaceEntity.owner_id.is_(None))
            .values(owner_id=admin_user_id)
        )
        return int(res.rowcount or 0)

    @staticmethod
    async def count_active_guests(session: AsyncSession) -> int:
        now = _utcnow_naive()
        res = await session.execute(
            select(func.count(UserEntity.id)).where(
                UserEntity.is_guest.is_(True),
                UserEntity.expires_at.is_not(None),
                UserEntity.expires_at > now,
            )
        )
        return int(res.scalar() or 0)

    @staticmethod
    async def bootstrap_admin_if_configured(session: AsyncSession) -> Optional[UserEntity]:
        username_raw = settings.bootstrap_admin_username
        password_raw = settings.bootstrap_admin_password
        # Wipe bootstrap password from runtime settings after reading once
        settings.bootstrap_admin_password = ""
        if not username_raw or not password_raw:
            return None
        if await AuthService.has_any_admin(session):
            return None
        try:
            username = validate_username(username_raw)
            password = validate_password(password_raw)
        except ValueError as exc:
            logger.warning("Skipping bootstrap admin creation: %s", exc)
            return None

        existing = await session.execute(
            select(UserEntity).where(UserEntity.username == username)
        )
        if existing.scalar_one_or_none():
            logger.warning("Skipping bootstrap admin creation: username already exists.")
            return None

        admin = UserEntity(
            id=f"usr_{uuid.uuid4().hex[:16]}",
            username=username,
            password_hash=await hash_password_async(password),
            role="admin",
            is_guest=False,
            expires_at=None,
            created_at=_utcnow_naive(),
        )
        session.add(admin)
        await session.flush()
        adopted = await AuthService.assign_unowned_workspaces_to_admin(session, admin.id)
        await session.commit()
        logger.info(
            "Bootstrapped admin user '%s' (adopted %d legacy workspace(s)).", username, adopted
        )
        return admin

    @staticmethod
    async def register_user(
        session: AsyncSession, username: str, password: str, role: Optional[str] = None
    ) -> UserEntity:
        clean_username = validate_username(username)
        clean_password = validate_password(password)
        assigned_role = role or "user"

        if assigned_role != "admin" and (
            clean_username in _RESERVED_NON_ADMIN_USERNAMES
            or clean_username.startswith("guest-")
        ):
            raise ValueError("That username is reserved.")

        existing = await session.execute(
            select(UserEntity).where(UserEntity.username == clean_username)
        )
        if existing.scalar_one_or_none():
            raise ValueError("That username is already taken.")

        user = UserEntity(
            id=f"usr_{uuid.uuid4().hex[:16]}",
            username=clean_username,
            password_hash=await hash_password_async(clean_password),
            role=assigned_role,
            is_guest=False,
            expires_at=None,
            created_at=_utcnow_naive(),
        )
        session.add(user)
        await session.flush()
        if assigned_role == "admin":
            await AuthService.assign_unowned_workspaces_to_admin(session, user.id)
        await session.commit()
        await session.refresh(user)
        return user

    @staticmethod
    async def authenticate_user(
        session: AsyncSession, username: str, password: str
    ) -> Optional[UserEntity]:
        clean_username = (username or "").strip().lower()
        if not clean_username or not password:
            return None
        res = await session.execute(
            select(UserEntity).where(UserEntity.username == clean_username)
        )
        user = res.scalar_one_or_none()
        if not user or user.is_guest:
            # Constant-effort dummy verify to avoid username enumeration timing side-channel
            await verify_password_async(password, _DUMMY_PASSWORD_HASH)
            return None
        if not await verify_password_async(password, user.password_hash):
            return None
        return user

    @staticmethod
    async def create_guest_sandbox(
        session: AsyncSession,
    ) -> Tuple[UserEntity, WorkspaceEntity, CollectionEntity]:
        now = _utcnow_naive()
        expires_at = now + datetime.timedelta(hours=settings.guest_workspace_ttl_hours)
        guest_suffix = uuid.uuid4().hex[:10]
        user = UserEntity(
            id=f"gst_{uuid.uuid4().hex[:16]}",
            username=f"guest-{guest_suffix}",
            password_hash=await hash_password_async(secrets.token_urlsafe(24)),
            role="guest",
            is_guest=True,
            expires_at=expires_at,
            created_at=now,
        )
        session.add(user)
        await session.flush()

        ws = WorkspaceEntity(
            id=str(uuid.uuid4()),
            name="Guest Sandbox",
            description=f"Private {settings.guest_workspace_ttl_hours}-hour temporary workspace (auto-purged on expiry).",
            owner_id=user.id,
            is_demo_public=False,
            created_at=now,
        )
        session.add(ws)
        await session.flush()

        col = CollectionEntity(
            id=str(uuid.uuid4()),
            workspace_id=ws.id,
            name="My Documents",
            description="Upload documents here to run private research investigations.",
            created_at=now,
        )
        session.add(col)
        await session.commit()
        await session.refresh(user)
        await session.refresh(ws)
        await session.refresh(col)
        return user, ws, col

    @staticmethod
    async def create_session(
        session: AsyncSession, user: UserEntity, ttl_hours: Optional[int] = None
    ) -> Tuple[str, UserSessionEntity]:
        now = _utcnow_naive()
        effective_hours = ttl_hours if ttl_hours is not None else settings.session_ttl_hours
        if user.is_guest:
            effective_hours = min(effective_hours, settings.guest_workspace_ttl_hours)
        expires_at = now + datetime.timedelta(hours=effective_hours)
        user_expiry = _ensure_naive_utc(user.expires_at)
        if user_expiry and user_expiry < expires_at:
            expires_at = user_expiry

        raw_token = secrets.token_urlsafe(32)
        sess = UserSessionEntity(
            id=hash_session_token(raw_token),
            user_id=user.id,
            expires_at=expires_at,
            created_at=now,
            last_seen_at=now,
        )
        session.add(sess)
        await session.flush()

        # Cap active sessions per user (evict oldest)
        existing_res = await session.execute(
            select(UserSessionEntity.id)
            .where(UserSessionEntity.user_id == user.id)
            .order_by(UserSessionEntity.created_at.desc())
        )
        session_ids = [row[0] for row in existing_res.all()]
        if len(session_ids) > _MAX_SESSIONS_PER_USER:
            stale_ids = session_ids[_MAX_SESSIONS_PER_USER:]
            await session.execute(
                delete(UserSessionEntity).where(UserSessionEntity.id.in_(stale_ids))
            )

        await session.commit()
        return raw_token, sess

    @staticmethod
    async def resolve_session(
        session: AsyncSession, raw_token: Optional[str]
    ) -> Optional[AuthUser]:
        await AuthService.purge_expired_guests(session, force=False)
        if not raw_token:
            return None
        token_hash = hash_session_token(raw_token)
        res = await session.execute(
            select(UserSessionEntity, UserEntity)
            .join(UserEntity, UserSessionEntity.user_id == UserEntity.id)
            .where(UserSessionEntity.id == token_hash)
        )
        row = res.first()
        if not row:
            return None
        sess_entity, user_entity = row
        now = _utcnow_naive()
        sess_exp = _ensure_naive_utc(sess_entity.expires_at)
        user_exp = _ensure_naive_utc(user_entity.expires_at)
        if (sess_exp and sess_exp <= now) or (user_exp and user_exp <= now):
            await session.execute(
                delete(UserSessionEntity).where(UserSessionEntity.id == sess_entity.id)
            )
            await session.commit()
            return None
        return _entity_to_auth_user(user_entity)

    @staticmethod
    async def revoke_session(session: AsyncSession, raw_token: Optional[str]) -> None:
        if not raw_token:
            return
        token_hash = hash_session_token(raw_token)
        await session.execute(
            delete(UserSessionEntity).where(UserSessionEntity.id == token_hash)
        )
        await session.commit()

    @staticmethod
    async def _delete_workspaces_for_user(session: AsyncSession, user_id: str) -> list[str]:
        ws_res = await session.execute(
            select(WorkspaceEntity).where(WorkspaceEntity.owner_id == user_id)
        )
        workspaces = ws_res.scalars().all()
        if not workspaces:
            return []
        ws_ids = [ws.id for ws in workspaces]
        col_res = await session.execute(
            select(CollectionEntity.id).where(CollectionEntity.workspace_id.in_(ws_ids))
        )
        col_ids = [row[0] for row in col_res.all()]
        doc_ids: list[str] = []
        if col_ids:
            doc_res = await session.execute(
                select(DocumentEntity.id).where(DocumentEntity.collection_id.in_(col_ids))
            )
            doc_ids = [row[0] for row in doc_res.all()]
        for ws in workspaces:
            await session.delete(ws)
        await session.flush()
        return doc_ids

    @staticmethod
    async def delete_guest_sandbox(session: AsyncSession, user_id: str) -> bool:
        res = await session.execute(
            select(UserEntity).where(UserEntity.id == user_id, UserEntity.is_guest.is_(True))
        )
        user = res.scalar_one_or_none()
        if not user:
            return False
        if _user_task_canceller is not None:
            try:
                _user_task_canceller(user.id)
            except Exception:
                pass
        doc_ids = await AuthService._delete_workspaces_for_user(session, user.id)
        await session.delete(user)
        await session.commit()
        if doc_ids:
            await asyncio.to_thread(_delete_document_files_for_workspace, doc_ids)
        return True

    @staticmethod
    async def purge_expired_guests(session: AsyncSession, force: bool = False) -> int:
        global _last_purge_monotonic
        now_mono = time.monotonic()
        if not force and (now_mono - _last_purge_monotonic) < _PURGE_INTERVAL_SECONDS:
            return 0
        async with _PURGE_LOCK:
            now_mono = time.monotonic()
            if not force and (now_mono - _last_purge_monotonic) < _PURGE_INTERVAL_SECONDS:
                return 0
            _last_purge_monotonic = now_mono

            now = _utcnow_naive()
            # Clean up expired sessions first
            await session.execute(
                delete(UserSessionEntity).where(UserSessionEntity.expires_at <= now)
            )

            # Find expired guest users
            guest_res = await session.execute(
                select(UserEntity).where(
                    UserEntity.is_guest.is_(True),
                    UserEntity.expires_at.is_not(None),
                    UserEntity.expires_at <= now,
                )
            )
            expired_guests = guest_res.scalars().all()
            if not expired_guests:
                await session.commit()
                return 0

            all_doc_ids: list[str] = []
            for guest in expired_guests:
                if _user_task_canceller is not None:
                    try:
                        _user_task_canceller(guest.id)
                    except Exception:
                        pass
                doc_ids = await AuthService._delete_workspaces_for_user(session, guest.id)
                all_doc_ids.extend(doc_ids)
                await session.delete(guest)
            await session.commit()
            if all_doc_ids:
                await asyncio.to_thread(_delete_document_files_for_workspace, all_doc_ids)
            logger.info("Purged %d expired guest sandbox(es).", len(expired_guests))
            return len(expired_guests)


async def get_optional_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> Optional[AuthUser]:
    if settings.auth_mode == "local":
        return LOCAL_ADMIN_USER
    raw_token = extract_session_token(request)
    return await AuthService.resolve_session(db, raw_token)


async def require_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> AuthUser:
    user = await get_optional_user(request, db)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Start a private guest sandbox or sign in.",
        )
    return user


async def require_admin(
    request: Request, db: AsyncSession = Depends(get_db)
) -> AuthUser:
    user = await require_user(request, db)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user


def can_read_workspace(ws: WorkspaceEntity, user: Optional[AuthUser]) -> bool:
    if settings.auth_mode == "local":
        return True
    if ws.is_demo_public:
        return True
    if user is None:
        return False
    return user.is_admin or ws.owner_id == user.id


def can_write_workspace(ws: WorkspaceEntity, user: Optional[AuthUser]) -> bool:
    if settings.auth_mode == "local":
        return True
    if user is None:
        return False
    return user.is_admin or ws.owner_id == user.id


async def authorize_workspace(
    db: AsyncSession,
    workspace_id: str,
    user: Optional[AuthUser],
    write: bool = False,
) -> WorkspaceEntity:
    res = await db.execute(select(WorkspaceEntity).where(WorkspaceEntity.id == workspace_id))
    ws = res.scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if write:
        if user is None:
            raise HTTPException(
                status_code=401,
                detail="Sign in or start a private guest sandbox to make changes.",
            )
        if not can_write_workspace(ws, user):
            raise HTTPException(
                status_code=403,
                detail="This workspace is read-only or belongs to another user.",
            )
    else:
        if not can_read_workspace(ws, user):
            if user is None:
                raise HTTPException(status_code=401, detail="Authentication required.")
            raise HTTPException(status_code=403, detail="Access to this workspace is denied.")
    return ws


async def authorize_collection(
    db: AsyncSession,
    collection_id: str,
    user: Optional[AuthUser],
    write: bool = False,
) -> Tuple[CollectionEntity, WorkspaceEntity]:
    res = await db.execute(select(CollectionEntity).where(CollectionEntity.id == collection_id))
    col = res.scalar_one_or_none()
    if not col:
        raise HTTPException(status_code=404, detail="Collection not found")
    ws = await authorize_workspace(db, col.workspace_id, user, write=write)
    return col, ws


async def authorize_document(
    db: AsyncSession,
    document_id: str,
    user: Optional[AuthUser],
    write: bool = False,
) -> Tuple[DocumentEntity, CollectionEntity, WorkspaceEntity]:
    res = await db.execute(select(DocumentEntity).where(DocumentEntity.id == document_id))
    doc = res.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    col, ws = await authorize_collection(db, doc.collection_id, user, write=write)
    return doc, col, ws


async def authorize_run(
    db: AsyncSession,
    run_id: str,
    user: Optional[AuthUser],
    write: bool = False,
) -> Tuple[ResearchRunEntity, CollectionEntity, WorkspaceEntity]:
    res = await db.execute(select(ResearchRunEntity).where(ResearchRunEntity.id == run_id))
    run = res.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Research run not found")
    col, ws = await authorize_collection(db, run.collection_id, user, write=write)
    return run, col, ws
