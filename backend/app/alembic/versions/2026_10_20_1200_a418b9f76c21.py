"""机器人支持切换模型 API 协议。"""

import sqlalchemy as sa
from alembic import op

revision = "a418b9f76c21"
down_revision = "e53719e43882"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("qqbot_ai_config") as batch:
        batch.add_column(sa.Column("provider", sa.String(32), nullable=False, server_default="openai", comment="模型API协议"))
        batch.add_column(sa.Column("tools_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1"), comment="是否启用AI工具调用"))
        batch.add_column(sa.Column("use_temperature", sa.Boolean(), nullable=False, server_default=sa.text("1"), comment="是否发送温度参数"))


def downgrade() -> None:
    with op.batch_alter_table("qqbot_ai_config") as batch:
        batch.drop_column("use_temperature")
        batch.drop_column("tools_enabled")
        batch.drop_column("provider")
