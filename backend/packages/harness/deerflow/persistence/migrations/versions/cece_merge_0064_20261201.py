"""Join upstream migrations through 0064 with the CeCe compatibility chain."""

revision = "cece_merge_0064_20261201"
down_revision = ("0064_coordination_channel_origin", "cece_merge_0060_20261125")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
