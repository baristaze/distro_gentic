"""A workspace's binding keeps when the last handle a viewer holds to the
port its kind declares lapses, so the sweep holds the instance past its
grace until then.

Revision ID: 202612121200
Revises: 202612101200
"""

from acme.om.storage.migrate import run_sql
from acme.om.storage.roles import DatabaseRole

revision = "202612121200"
down_revision = "202612101200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_sql(
        DatabaseRole.CORE, "202612121200_a_viewers_live_handle_holds_its_sessions_instance.up.sql"
    )


def downgrade() -> None:
    run_sql(
        DatabaseRole.CORE, "202612121200_a_viewers_live_handle_holds_its_sessions_instance.down.sql"
    )
