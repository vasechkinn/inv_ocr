"""initial

Revision ID: 0001
Revises:
Create Date: 2026-12-14 21:08:57.727167

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "ocr_cache",
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "ocr_payload_json",
            sa.Text().with_variant(mysql.LONGTEXT(), "mysql"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("file_hash"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("hashed_password", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
    op.create_table(
        "buyers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("fio", sa.String(length=256), nullable=True),
        sa.Column("inn_b", sa.String(length=12), nullable=True),
        sa.Column("kpp", sa.String(length=9), nullable=True),
        sa.Column("buyer_company", sa.String(length=256), nullable=True),
        sa.Column("normalized_name", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_buyers_inn_b"), "buyers", ["inn_b"], unique=False)
    op.create_index(op.f("ix_buyers_user_id"), "buyers", ["user_id"], unique=False)
    op.create_index(
        "ix_buyers_user_name", "buyers", ["user_id", "normalized_name"], unique=False
    )
    op.create_table(
        "suppliers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("inn_sup", sa.String(length=12), nullable=True),
        sa.Column("kpp", sa.String(length=9), nullable=True),
        sa.Column("num_acc", sa.String(length=20), nullable=True),
        sa.Column("bik", sa.String(length=9), nullable=True),
        sa.Column("corr_account", sa.String(length=20), nullable=True),
        sa.Column("bank_name", sa.String(length=256), nullable=True),
        sa.Column("name_sup", sa.String(length=256), nullable=True),
        sa.Column("normalized_name", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_suppliers_inn_sup"), "suppliers", ["inn_sup"], unique=False
    )
    op.create_index(
        op.f("ix_suppliers_user_id"), "suppliers", ["user_id"], unique=False
    )
    op.create_index(
        "ix_suppliers_user_name",
        "suppliers",
        ["user_id", "normalized_name"],
        unique=False,
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_type", sa.String(length=16), nullable=False),
        sa.Column("document_number", sa.String(length=64), nullable=True),
        sa.Column("date", sa.Date(), nullable=True),
        sa.Column("summ", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("nds_percent", sa.Integer(), nullable=True),
        sa.Column("nds_sum", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column(
            "currency", sa.String(length=8), server_default="RUB", nullable=False
        ),
        sa.Column("file_hash", sa.String(length=64), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=True),
        sa.Column(
            "raw_text", sa.Text().with_variant(mysql.LONGTEXT(), "mysql"), nullable=True
        ),
        sa.Column("buyer_id", sa.Integer(), nullable=True),
        sa.Column("supplier_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["buyer_id"],
            ["buyers.id"],
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"],
            ["suppliers.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_documents_file_hash"), "documents", ["file_hash"], unique=False
    )
    op.create_index(
        "ix_documents_user_file_hash",
        "documents",
        ["user_id", "file_hash"],
        unique=False,
    )
    op.create_index(
        op.f("ix_documents_user_id"), "documents", ["user_id"], unique=False
    )
    op.create_index(
        "ix_documents_user_type_id",
        "documents",
        ["user_id", "document_type", "id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("documents")
    op.drop_table("suppliers")
    op.drop_table("buyers")
    op.drop_table("users")
    op.drop_table("ocr_cache")
