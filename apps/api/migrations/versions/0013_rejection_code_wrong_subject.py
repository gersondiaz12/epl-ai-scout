"""report_rejected_claims: wrong_subject code

A claim whose quote attaches a player's number to another named player (the
style match, or the subject instead of the match) is rejected as
"wrong_subject".

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-07 21:00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODES = [
    "bad_shape",
    "number_in_words",
    "date_in_prose",
    "unclaimed_number",
    "claim_not_in_prose",
    "quote_not_found",
    "unknown_field",
    "text_value_mismatch",
    "value_mismatch",
    "too_precise",
    "too_coarse",
    "wrong_scale",
    "wrong_sign",
]


def _codes(codes: list[str]) -> None:
    name = op.f("ck_report_rejected_claims_code")
    op.drop_constraint(name, "report_rejected_claims", type_="check")
    listed = ", ".join(f"'{c}'" for c in codes)
    op.create_check_constraint(name, "report_rejected_claims", f"code IN ({listed})")


def upgrade() -> None:
    _codes([*CODES, "wrong_subject"])


def downgrade() -> None:
    op.execute("DELETE FROM report_rejected_claims WHERE code = 'wrong_subject'")
    _codes(CODES)
