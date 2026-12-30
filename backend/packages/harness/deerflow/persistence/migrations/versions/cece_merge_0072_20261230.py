"""Join upstream migrations through 0072 with the CeCe compatibility chain."""

revision = "cece_merge_0072_20261230"
down_revision = ("0072_scheduled_cron_cursor", "cece_merge_0070_20261228")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
