"""init records

Revision ID: 0001
Revises:
Create Date: 2026-11-28
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 旧 v0.1.1 库没有 alembic_version；这条迁移必须可重复执行。
    op.execute("""
        CREATE TABLE IF NOT EXISTS records (
            id VARCHAR(24) NOT NULL,
            kind VARCHAR(48) NOT NULL,
            status VARCHAR(16) NOT NULL,
            fields JSON NOT NULL,
            result JSON NOT NULL,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            PRIMARY KEY (id)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_records_kind ON records (kind)")


def downgrade() -> None:
    op.drop_table("records")
