"""A validation session keeps the session whose work it validates, if one,
so its check runs on that session's pin: its base and its side of its
tenant's wall.

Revision ID: 202612101200
Revises: 202611241954
"""

from acme.om.storage.migrate import run_sql
from acme.om.storage.roles import DatabaseRole

revision = "202612101200"
down_revision = "202611241954"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql(
        DatabaseRole.CORE,
        "202612101200_a_validation_session_keeps_the_session_whose_work_it_validates.up.sql",
    )


def downgrade() -> None:
    run_sql(
        DatabaseRole.CORE,
        "202612101200_a_validation_session_keeps_the_session_whose_work_it_validates.down.sql",
    )
