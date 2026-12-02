"""保存 QQ 机器人图生图 API 配置。"""

import sqlalchemy as sa
from alembic import op

revision = "7124b49e4c70"
down_revision = "088ee094dc93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "qqbot_image_edit_config",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("qqbot_image_edit_config")
