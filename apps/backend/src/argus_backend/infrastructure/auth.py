"""Local credential store and request authentication.

Each principal (operator, agent, one executor per UAV) holds a random bearer token. Only the
token's SHA-256 is stored, in a git-ignored JSON file. A request's identity is derived from
its credential alone: payload or header claims such as ``actor`` never grant authority.
"""

import fcntl
import grp
import hashlib
import hmac
import json
import os
import pwd
import re
import secrets
import stat
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from argus_contracts import (
    PERMITTED_SCOPES,
    Principal,
    PrincipalKind,
    RejectionReason,
    Scope,
)
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from argus_backend.infrastructure.rejections import RejectionError

TOKEN_PREFIX = "argus_"
"""Recognizable prefix so tokens can be found and redacted in recorded text."""

STORE_SCHEMA_VERSION = 1


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


SCRYPT = {"n": 2**14, "r": 8, "p": 1}
"""Password hashing cost (stdlib ``hashlib.scrypt``, about 50 ms per check)."""
MIN_PASSWORD_LENGTH = 12
_NAME = re.compile(r"^[a-z][a-z0-9._-]{1,31}$")


def hash_password(password: str, salt: bytes | None = None, **cost: int) -> dict:
    salt = salt or secrets.token_bytes(16)
    cost = cost or SCRYPT
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, dklen=32, **cost)
    return {"scheme": "scrypt", "salt": salt.hex(), "hash": digest.hex(), **cost}


def password_matches(password: str, stored: dict) -> bool:
    cost = {key: int(stored[key]) for key in ("n", "r", "p")}
    candidate = hash_password(password, bytes.fromhex(stored["salt"]), **cost)
    return hmac.compare_digest(candidate["hash"], stored["hash"])


@dataclass(frozen=True)
class StoredPrincipal:
    principal: Principal
    token_sha256: str
    created_at: datetime
    revoked_at: datetime | None = None
    name: str | None = None
    """Operator sign-in name for the dashboard (optional; tokens keep working)."""
    password: dict | None = None
    """Salted scrypt hash for dashboard sign-in; operators only. Never the password."""

    def to_json(self) -> dict:
        body = {
            "principal": self.principal.model_dump(mode="json"),
            "token_sha256": self.token_sha256,
            "created_at": self.created_at.isoformat(),
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
        }
        if self.name is not None:
            body["name"] = self.name
        if self.password is not None:
            body["password"] = self.password
        return body

    @classmethod
    def from_json(cls, data: dict) -> "StoredPrincipal":
        digest = data["token_sha256"]
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("token_sha256 must be a lowercase SHA-256 hex digest")
        revoked = data.get("revoked_at")
        principal = Principal.model_validate(data["principal"])
        name, password = data.get("name"), data.get("password")
        if name is not None and not _NAME.match(name):
            raise ValueError(f"invalid principal name {name!r}")
        if password is not None and principal.kind is not PrincipalKind.OPERATOR:
            raise ValueError("only operators may have a sign-in password")
        return cls(
            principal=principal,
            token_sha256=digest,
            created_at=datetime.fromisoformat(data["created_at"]),
            revoked_at=datetime.fromisoformat(revoked) if revoked else None,
            name=name,
            password=password,
        )


def _is_private_group(gid: int) -> bool:
    """True for a user-private group: the effective user's own group with no other member.

    Ubuntu/Debian (``USERGROUPS_ENAB``) give each user such a group and a umask of 002, so a
    checkout's ``data/`` is group-writable, yet no other user can write through that group.
    """

    try:
        user = pwd.getpwuid(os.geteuid())
        group = grp.getgrgid(gid)
    except KeyError:
        return False
    if gid != user.pw_gid or group.gr_name != user.pw_name:
        return False
    if any(member != user.pw_name for member in group.gr_mem):
        return False
    return all(entry.pw_gid != gid or entry.pw_uid == user.pw_uid for entry in pwd.getpwall())


class PrincipalStore:
    """Reads and atomically rewrites the credential file (owner-only permissions).

    ``add`` and ``revoke`` hold an exclusive lock from load to save, so concurrent admin
    commands cannot overwrite each other (a lost update could silently undo a revocation).
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock_path = path.with_name(path.name + ".lock")

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Refuse an unsafe directory before issuing anything: a token printed into a store
        # that later fails to load could never be used.
        self._require_private_directory()
        descriptor = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)  # closing releases the lock

    def _require_private(self) -> None:
        """Refuse a store that another local user could replace or edit."""

        file_stat = self.path.stat()
        if file_stat.st_uid != os.geteuid() or file_stat.st_mode & 0o022:
            raise PermissionError(
                f"{self.path} must be owned by this user and not group/world-writable"
            )
        self._require_private_directory()

    def _require_private_directory(self) -> None:
        """Only this user may replace files in the store's directory.

        Accepted: no group/world write, a sticky directory, or group write through the
        user's own private group (the Ubuntu/Debian umask-002 default).
        """

        directory = self.path.parent.stat()
        if directory.st_mode & stat.S_ISVTX:
            return
        if directory.st_mode & 0o002 or (
            directory.st_mode & 0o020 and not _is_private_group(directory.st_gid)
        ):
            raise PermissionError(
                f"{self.path.parent} must not be writable by other users "
                f"(run: chmod go-w {self.path.parent})"
            )

    def load(self) -> list[StoredPrincipal]:
        if not self.path.exists():
            return []
        self._require_private()
        document = json.loads(self.path.read_text(encoding="utf-8"))
        if document.get("schema_version") != STORE_SCHEMA_VERSION:
            raise ValueError(f"unsupported principal store version in {self.path}")
        records = [StoredPrincipal.from_json(item) for item in document["principals"]]
        ids = [r.principal.principal_id for r in records]
        digests = [r.token_sha256 for r in records]
        names = [r.name for r in records if r.name is not None]
        if (
            len(set(ids)) != len(ids)
            or len(set(digests)) != len(digests)
            or len(set(names)) != len(names)
        ):
            raise ValueError(f"duplicate principal, credential or name in {self.path}")
        return records

    def save(self, records: list[StoredPrincipal]) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        body = {
            "schema_version": STORE_SCHEMA_VERSION,
            "principals": [record.to_json() for record in records],
        }
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".principals-")
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(body, handle, indent=2)
                handle.write("\n")
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def add(
        self,
        kind: PrincipalKind,
        *,
        uav_id: str | None = None,
        scopes: frozenset[Scope] | None = None,
    ) -> tuple[Principal, str]:
        """Create a principal and return it with its token. The token is never stored."""

        principal = Principal(
            schema_version=1,
            principal_id=uuid4(),
            kind=kind,
            scopes=tuple(scopes if scopes is not None else PERMITTED_SCOPES[kind]),
            uav_id=uav_id,
        )
        token = new_token()
        with self._exclusive():
            records = self.load()
            records.append(
                StoredPrincipal(
                    principal=principal,
                    token_sha256=token_digest(token),
                    created_at=datetime.now(UTC),
                )
            )
            self.save(records)
        return principal, token

    def set_password(
        self, name: str, password: str, *, principal_id: UUID | None = None
    ) -> StoredPrincipal:
        """Give an operator a sign-in name and password (``principal_id`` assigns the name)."""

        if not _NAME.match(name):
            raise ValueError("names are 2–32 lowercase letters, digits, '.', '_' or '-'")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"passwords need at least {MIN_PASSWORD_LENGTH} characters")
        with self._exclusive():
            records = self.load()
            for index, record in enumerate(records):
                target = (
                    record.principal.principal_id == principal_id
                    if principal_id is not None
                    else record.name == name
                )
                if not target:
                    continue
                if record.principal.kind is not PrincipalKind.OPERATOR:
                    raise ValueError("only operators can sign in with a password")
                if record.revoked_at is not None:
                    raise ValueError("this principal is revoked")
                if any(r.name == name and r is not record for r in records):
                    raise ValueError(f"the name {name!r} is already used")
                records[index] = replace(record, name=name, password=hash_password(password))
                self.save(records)
                return records[index]
        raise KeyError(
            f"no principal {principal_id}"
            if principal_id
            else f"no operator named {name!r} (pass --principal-id to name one)"
        )

    def revoke(self, principal_id: UUID) -> StoredPrincipal:
        with self._exclusive():
            records = self.load()
            for index, record in enumerate(records):
                if record.principal.principal_id == principal_id:
                    if record.revoked_at is None:
                        records[index] = replace(record, revoked_at=datetime.now(UTC))
                        self.save(records)
                    return records[index]
        raise KeyError(f"no principal {principal_id}")


_DUMMY_PASSWORD = hash_password("argus-dummy-password", b"0" * 16)
"""Checked when the name is unknown, so timing does not reveal which names exist."""


class Authenticator:
    """Resolves bearer tokens to principals, reloading the store when it changes on disk."""

    def __init__(self, store: PrincipalStore) -> None:
        self._store = store
        # (file stamp, records) replaced together under the lock: requests run in a threadpool,
        # and a stale record list paired with a newer stamp would keep a revoked key valid.
        self._snapshot: tuple[tuple[int, int, int] | None, list[StoredPrincipal]] = (None, [])
        self._lock = threading.Lock()

    def refresh(self) -> int:
        """Load the store now (raising if it is invalid); returns the active principal count."""

        return sum(1 for record in self._current() if record.revoked_at is None)

    def _current(self) -> list[StoredPrincipal]:
        with self._lock:
            try:
                file_stat = self._store.path.stat()
                # The inode changes on every atomic replace, even if mtime and size do not.
                stamp = (file_stat.st_ino, file_stat.st_mtime_ns, file_stat.st_size)
            except FileNotFoundError:
                stamp = None
            if stamp != self._snapshot[0]:
                self._snapshot = (stamp, self._store.load() if stamp else [])
            return self._snapshot[1]

    def principal(self, principal_id: UUID) -> Principal | None:
        """The active (unrevoked) principal with this ID, e.g. the agent the backend acts for."""

        for record in self._current():
            if record.principal.principal_id == principal_id and record.revoked_at is None:
                return record.principal
        return None

    def verify_password(self, name: str, password: str) -> Principal | None:
        """The active operator with this name and password, or ``None`` (same cost either way)."""

        record = next((r for r in self._current() if r.name == name), None)
        stored = record.password if record else None
        matches = password_matches(password, stored or _DUMMY_PASSWORD)
        if record is None or stored is None or not matches or record.revoked_at is not None:
            return None
        return record.principal if record.principal.kind is PrincipalKind.OPERATOR else None

    def authenticate(self, token: str) -> Principal | None:
        digest = token_digest(token)
        match: Principal | None = None
        for record in self._current():
            # Compare against every record so timing does not reveal which one matched.
            if hmac.compare_digest(digest, record.token_sha256) and record.revoked_at is None:
                match = record.principal
        return match


_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="ArgusBearer",
    description="Per-principal token issued by `argus-admin principals add`.",
)


def current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """The authenticated principal. Never derived from request bodies or role headers."""

    if credentials is None:
        raise RejectionError(
            401, RejectionReason.MALFORMED, "a bearer credential is required", authenticate=True
        )
    principal = request.app.state.authenticator.authenticate(credentials.credentials)
    if principal is None:
        # A dashboard sign-in session (features/auth/sessions.py), resolved to its operator.
        resolver = getattr(request.app.state, "session_resolver", None)
        principal = resolver(credentials.credentials) if resolver else None
    if principal is None:
        raise RejectionError(
            401,
            RejectionReason.WRONG_PRINCIPAL,
            "unknown or revoked credential",
            authenticate=True,
        )
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def require_scope(scope: Scope) -> Callable[[Principal], Principal]:
    """Dependency factory: the caller's principal must hold ``scope``."""

    def dependency(principal: CurrentPrincipal) -> Principal:
        if scope not in principal.scopes:
            raise RejectionError(
                403,
                RejectionReason.MISSING_SCOPE,
                f"{principal.kind.value} principal lacks {scope.value}",
            )
        return principal

    return dependency


def require_executor_for(principal: Principal, uav_id: str) -> Principal:
    """An executor may act only for the UAV its credential is bound to."""

    if principal.kind is not PrincipalKind.EXECUTOR or principal.uav_id != uav_id:
        raise RejectionError(
            403,
            RejectionReason.WRONG_PRINCIPAL,
            "credential is not the executor for the requested UAV",
        )
    return principal
