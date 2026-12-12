"""Which request produced each sighting annotation state: in flight or after landing (#162).

Adds ``request_kind`` to ``semantic_annotations``: the annotation worker's request kind
(``first_sighting``, ``reinspection`` or ``after_landing``). An after-landing request describes
the first sighting's own crop capture, so the capture's ``selection`` alone cannot tell the two
apart. A nullable column added in place (SQLite ``ADD COLUMN``), so 0012's immutability
triggers stay; null for states appended before it (read as the capture's selection).

Revision ID: 0016_annotation_request_kind
Revises: 0015_observation_sync
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_annotation_request_kind"
down_revision: str | None = "0015_observation_sync"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "semantic_annotations", sa.Column("request_kind", sa.String(length=32), nullable=True)
    )


def downgrade() -> None:
    for action in ("update", "delete"):
        op.execute(f"DROP TRIGGER IF EXISTS semantic_annotations_no_{action}")
    with op.batch_alter_table("semantic_annotations", schema=None) as batch_op:
        batch_op.drop_column("request_kind")
    for action in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER semantic_annotations_no_{action.lower()} BEFORE {action} "
            "ON semantic_annotations "
            "BEGIN SELECT RAISE(ABORT, 'semantic_annotations rows are immutable'); END"
        )
