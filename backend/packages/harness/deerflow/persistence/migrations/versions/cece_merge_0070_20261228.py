"""Join upstream migrations through 0070 with the CeCe compatibility chain."""

revision = "cece_merge_0070_20261228"
down_revision = ("0070_group_shared_agents", "cece_merge_0067_20261214")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
