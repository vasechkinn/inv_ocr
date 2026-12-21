from datetime import date as dt
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, Text, func
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (Index("ix_suppliers_user_name", "user_id", "normalized_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    inn_sup: Mapped[str | None] = mapped_column(String(12), index=True)
    kpp: Mapped[str | None] = mapped_column(String(9))
    num_acc: Mapped[str | None] = mapped_column(String(20))
    bik: Mapped[str | None] = mapped_column(String(9))
    corr_account: Mapped[str | None] = mapped_column(String(20))
    bank_name: Mapped[str | None] = mapped_column(String(256))
    name_sup: Mapped[str | None] = mapped_column(String(256))
    normalized_name: Mapped[str | None] = mapped_column(String(256))


class Buyer(Base):
    __tablename__ = "buyers"
    __table_args__ = (Index("ix_buyers_user_name", "user_id", "normalized_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    fio: Mapped[str | None] = mapped_column(String(256))
    inn_b: Mapped[str | None] = mapped_column(String(12), index=True)
    kpp: Mapped[str | None] = mapped_column(String(9))
    buyer_company: Mapped[str | None] = mapped_column(String(256))
    normalized_name: Mapped[str | None] = mapped_column(String(256))


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_user_type_id", "user_id", "document_type", "id"),
        Index("ix_documents_user_file_hash", "user_id", "file_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(16))
    document_number: Mapped[str | None] = mapped_column(String(64))
    date: Mapped[dt | None] = mapped_column(Date)
    summ: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    nds_percent: Mapped[int | None]
    nds_sum: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(
        String(8), default="RUB", server_default="RUB"
    )
    file_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    original_filename: Mapped[str | None] = mapped_column(String(255))
    raw_text: Mapped[str | None] = mapped_column(
        Text().with_variant(LONGTEXT(), "mysql")
    )
    buyer_id: Mapped[int | None] = mapped_column(ForeignKey("buyers.id"))
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
    )
    supplier: Mapped[Supplier | None] = relationship()
    buyer: Mapped[Buyer | None] = relationship()


class OcrCache(Base):
    __tablename__ = "ocr_cache"

    file_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    ocr_payload_json: Mapped[str] = mapped_column(
        Text().with_variant(LONGTEXT(), "mysql")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
