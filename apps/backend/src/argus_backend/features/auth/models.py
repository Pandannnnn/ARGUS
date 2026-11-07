"""Dashboard sign-in sessions for operators (M1-UI01).

A session token is shown once at sign-in and stored only as its SHA-256. Sessions never
expire on their own (owner decision: 24/7 supervision); signing out revokes one.
"""

from datetime import datetime
from uuid import UUID

from argus_backend.infrastructure.database import Base, UtcDateTime
from sqlalchemy import String, Uuid
from sqlalchemy.orm import Mapped, mapped_column


class OperatorSession(Base):
    __tablename__ = "operator_sessions"

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    principal_id: Mapped[UUID] = mapped_column(Uuid)
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_used_at: Mapped[datetime] = mapped_column(UtcDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
