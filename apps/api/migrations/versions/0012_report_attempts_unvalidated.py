"""report attempts: unvalidated drafts

Until the grounding validator exists, a schema-valid draft is stored as
"unvalidated" (never "passed"), keeps its draft, and is the cached answer for
its report key (at most one per key).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-07 19:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS_OLD = "'passed', 'rejected', 'refused', 'truncated', 'unparseable', 'api_error'"
STATUS_NEW = (
    "'passed', 'unvalidated', 'rejected', 'refused', 'truncated', 'unparseable', 'api_error'"
)
DRAFT = "validation_status NOT IN ({}) OR (draft IS NOT NULL AND jsonb_typeof(draft) = 'object')"
KEY = [
    "player_id",
    "club_id",
    "slot",
    "facts_hash",
    "model_requested",
    "prompt_version",
    "schema_version",
]


def _checks(statuses: str, with_draft: str) -> None:
    for name, condition in (
        ("validation_status", f"validation_status IN ({statuses})"),
        ("draft_when_validated", DRAFT.format(with_draft)),
    ):
        full = op.f(f"ck_report_attempts_{name}")
        op.drop_constraint(full, "report_attempts", type_="check")
        op.create_check_constraint(full, "report_attempts", condition)


def upgrade() -> None:
    _checks(STATUS_NEW, "'passed', 'rejected', 'unvalidated'")
    op.create_index(
        "uq_report_attempts_unvalidated_key",
        "report_attempts",
        KEY,
        unique=True,
        postgresql_where=sa.text("validation_status = 'unvalidated'"),
    )


def downgrade() -> None:
    op.drop_index("uq_report_attempts_unvalidated_key", table_name="report_attempts")
    op.execute("DELETE FROM report_attempts WHERE validation_status = 'unvalidated'")
    _checks(STATUS_OLD, "'passed', 'rejected'")
