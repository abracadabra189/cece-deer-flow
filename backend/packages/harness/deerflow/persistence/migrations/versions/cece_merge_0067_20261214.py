"""Join upstream migrations through 0067 with the CeCe compatibility chain."""

revision = "cece_merge_0067_20261214"
down_revision = ("0067_batch_item_provider_backoff", "cece_merge_0064_20261201")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
