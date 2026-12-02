"""保存多套 AI API 与自动切换设置。"""

import sqlalchemy as sa
from alembic import op

revision = "c729a84f0e31"
down_revision = "a418b9f76c21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("qqbot_ai_config") as batch:
        batch.add_column(sa.Column("api_profiles", sa.JSON(), nullable=True, comment="多套AI API配置(令牌加密)"))
        batch.add_column(sa.Column("active_profile_id", sa.String(64), nullable=False, server_default="", comment="首选AI API配置ID"))
        batch.add_column(sa.Column("auto_failover", sa.Boolean(), nullable=False, server_default=sa.text("1"), comment="失败自动切换备用API"))


def downgrade() -> None:
    with op.batch_alter_table("qqbot_ai_config") as batch:
        batch.drop_column("auto_failover")
        batch.drop_column("active_profile_id")
        batch.drop_column("api_profiles")
