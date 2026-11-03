"""Local credential store and request authentication.

Each principal (operator, agent, one executor per UAV) holds a random bearer token. Only the
token's SHA-256 is stored, in a git-ignored JSON file. A request's identity is derived from
its credential alone: payload or header claims such as ``actor`` never grant authority.
"""

import hashlib
import hmac
import json
import os
import secrets
import tempfile
from collections.abc import Callable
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


@dataclass(frozen=True)
class StoredPrincipal:
    principal: Principal
    token_sha256: str
    created_at: datetime
    revoked_at: datetime | None = None

    def to_json(self) -> dict:
        return {
            "principal": self.principal.model_dump(mode="json"),
            "token_sha256": self.token_sha256,
            "created_at": self.created_at.isoformat(),
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
        }

    @classmethod
    def from_json(cls, data: dict) -> "StoredPrincipal":
        digest = data["token_sha256"]
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("token_sha256 must be a lowercase SHA-256 hex digest")
        revoked = data.get("revoked_at")
        return cls(
            principal=Principal.model_validate(data["principal"]),
            token_sha256=digest,
            created_at=datetime.fromisoformat(data["created_at"]),
            revoked_at=datetime.fromisoformat(revoked) if revoked else None,
        )


class PrincipalStore:
    """Reads and atomically rewrites the credential file (owner-only permissions)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[StoredPrincipal]:
        if not self.path.exists():
            return []
        document = json.loads(self.path.read_text(encoding="utf-8"))
        if document.get("schema_version") != STORE_SCHEMA_VERSION:
            raise ValueError(f"unsupported principal store version in {self.path}")
        records = [StoredPrincipal.from_json(item) for item in document["principals"]]
        ids = [r.principal.principal_id for r in records]
        digests = [r.token_sha256 for r in records]
        if len(set(ids)) != len(ids) or len(set(digests)) != len(digests):
            raise ValueError(f"duplicate principal or credential in {self.path}")
        return records

    def save(self, records: list[StoredPrincipal]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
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

    def revoke(self, principal_id: UUID) -> StoredPrincipal:
        records = self.load()
        for index, record in enumerate(records):
            if record.principal.principal_id == principal_id:
                if record.revoked_at is None:
                    records[index] = replace(record, revoked_at=datetime.now(UTC))
                    self.save(records)
                return records[index]
        raise KeyError(f"no principal {principal_id}")


class Authenticator:
    """Resolves bearer tokens to principals, reloading the store when it changes on disk."""

    def __init__(self, store: PrincipalStore) -> None:
        self._store = store
        self._stamp: tuple[int, int] | None = None
        self._records: list[StoredPrincipal] = []

    def _current(self) -> list[StoredPrincipal]:
        try:
            stat = self._store.path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            stamp = None
        if stamp != self._stamp:
            self._records = self._store.load() if stamp else []
            self._stamp = stamp
        return self._records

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
            f"credential is not the executor for {uav_id}",
        )
    return principal
