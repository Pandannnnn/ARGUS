"""Sign in with an operator name and password, resolve session tokens, sign out."""

import time
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

from argus_backend.features.auth.models import OperatorSession
from argus_backend.infrastructure.auth import (
    Authenticator,
    CurrentPrincipal,
    new_token,
    token_digest,
)
from argus_backend.infrastructure.database import Database, DbSession
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import Principal, PrincipalKind, RejectionReason, RejectionResult
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
SESSION_PREFIX = "argus_s_"
"""Session tokens start with ``argus_`` too, so the run recorder redacts them."""
FAILED_SIGN_IN_DELAY_S = 0.5
LAST_USED_RESOLUTION = timedelta(minutes=1)
"""``last_used_at`` is written at most once a minute (the dashboard polls every second)."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(_Model):
    username: Annotated[str, Field(min_length=1, max_length=64)]
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class LoginResponse(_Model):
    token: str
    """Bearer token for this browser; it lasts until sign-out."""
    name: str
    principal: Principal


class LogoutResponse(_Model):
    signed_out: bool


def session_resolver(database: Database, authenticator: Authenticator):
    """``token → operator Principal`` for active sessions, used by ``current_principal``."""

    def resolve(token: str) -> Principal | None:
        if not token.startswith(SESSION_PREFIX):
            return None
        with database.unit_of_work() as session:
            row = session.scalars(
                select(OperatorSession).where(
                    OperatorSession.token_sha256 == token_digest(token),
                    OperatorSession.revoked_at.is_(None),
                )
            ).one_or_none()
            if row is None:
                return None
            principal = authenticator.principal(row.principal_id)
            if principal is None or principal.kind is not PrincipalKind.OPERATOR:
                return None  # the operator was revoked: every session of theirs stops working
            now = datetime.now(UTC)
            if now - row.last_used_at >= LAST_USED_RESOLUTION:
                row.last_used_at = now
            return principal

    return resolve


@router.post(
    "/login",
    response_model=LoginResponse,
    responses={401: {"model": RejectionResult}},
    summary="Sign in to the dashboard with an operator name and password",
)
def login(body: LoginRequest, request: Request, session: DbSession) -> LoginResponse:
    principal = request.app.state.authenticator.verify_password(body.username, body.password)
    if principal is None:
        time.sleep(FAILED_SIGN_IN_DELAY_S)
        raise RejectionError(401, RejectionReason.WRONG_PRINCIPAL, "wrong username or password")
    token = SESSION_PREFIX + new_token().removeprefix("argus_")
    now = datetime.now(UTC)
    session.add(
        OperatorSession(
            session_id=uuid4(),
            principal_id=principal.principal_id,
            token_sha256=token_digest(token),
            created_at=now,
            last_used_at=now,
        )
    )
    return LoginResponse(token=token, name=body.username, principal=principal)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    responses={401: {"model": RejectionResult}, 409: {"model": RejectionResult}},
    summary="Sign out: revoke this dashboard session",
)
def logout(
    request: Request,
    session: DbSession,
    principal: CurrentPrincipal,
) -> LogoutResponse:
    header = request.headers.get("authorization", "")
    token = header.split(" ", 1)[1].strip() if " " in header else ""
    row = session.scalars(
        select(OperatorSession).where(OperatorSession.token_sha256 == token_digest(token))
    ).one_or_none()
    if row is None or row.principal_id != principal.principal_id:
        raise RejectionError(
            409, RejectionReason.INVALID_TRANSITION, "this credential is not a sign-in session"
        )
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
    return LogoutResponse(signed_out=True)
