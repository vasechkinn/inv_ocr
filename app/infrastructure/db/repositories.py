from collections.abc import Iterator

from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app.domain.documents import DocumentData, DocumentFilters
from app.domain.models import ExtractionResult
from app.domain.validators import normalize_company_name

from .models import Buyer, Document, OcrCache, Supplier, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def add_user(db: Session, email: str, hashed_password: str) -> User:
    user = User(email=email, hashed_password=hashed_password)
    db.add(user)
    db.flush()
    db.refresh(user)
    return user


def lock_document_owner(db: Session, user_id: int) -> None:
    # Сериализуем поиск и вставку контрагентов перед блокировкой документов.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(User).where(User.id == user_id).values(id=User.id))
    else:
        db.execute(select(User.id).where(User.id == user_id).with_for_update())


def _party[Party: (Supplier, Buyer)](
    db: Session,
    model: type[Party],
    user_id: int,
    inn_key: str,
    name_key: str,
    values: dict[str, str | None],
    *,
    editing: bool,
) -> Party | None:
    if not any(values.values()):
        return None
    inn = values[inn_key]
    name = normalize_company_name(values[name_key] or values.get("fio"))[:256]
    values["normalized_name"] = name or None
    inn_col = getattr(model, inn_key)
    stmt = select(model).where(model.user_id == user_id).order_by(model.id.desc())
    # У одного ИНН может быть несколько расчётных счетов. Не подставляем чужой
    # счёт в экспорт и не перетираем реквизиты старых документов.
    if model is Supplier:
        for key in ("num_acc", "bik", "corr_account"):
            if values[key]:
                stmt = stmt.where(getattr(model, key) == values[key])
    existing = db.scalar(stmt.where(inn_col == inn).limit(1)) if inn else None
    if existing is None and name:
        by_name = stmt.where(model.normalized_name == name)
        if inn:
            by_name = by_name.where(inn_col.is_(None))
        existing = db.scalar(by_name.limit(1))
    if existing and not editing:
        for key, value in values.items():
            if value and not getattr(existing, key):
                setattr(existing, key, value)
        return existing
    # Правка одного документа не должна менять реквизиты других.
    if existing and all(getattr(existing, k) == v for k, v in values.items()):
        return existing
    party = model(user_id=user_id, **values)
    db.add(party)
    db.flush()
    return party


def get_or_create_supplier(
    db: Session,
    user_id: int,
    data: ExtractionResult,
    *,
    editing: bool = False,
) -> Supplier | None:
    return _party(
        db,
        Supplier,
        user_id,
        "inn_sup",
        "name_sup",
        {
            "inn_sup": data.provider_inn,
            "name_sup": data.provider_name,
            "kpp": data.provider_kpp,
            "num_acc": data.provider_account,
            "bik": data.provider_bik,
            "corr_account": data.provider_corr_account,
            "bank_name": data.provider_bank,
        },
        editing=editing,
    )


def get_or_create_buyer(
    db: Session,
    user_id: int,
    data: ExtractionResult,
    *,
    editing: bool = False,
) -> Buyer | None:
    return _party(
        db,
        Buyer,
        user_id,
        "inn_b",
        "buyer_company",
        {
            "inn_b": data.buyer_inn,
            "buyer_company": data.buyer_name,
            "kpp": data.buyer_kpp,
            "fio": data.buyer_fio,
        },
        editing=editing,
    )


def find_duplicate_document(
    db: Session, user_id: int, data: DocumentData
) -> Document | None:
    fields = data.fields
    conditions = []
    if data.file_hash:
        conditions.append(Document.file_hash == data.file_hash)
    if (
        fields.document_number
        and fields.date
        and fields.summa is not None
        and (fields.provider_inn or fields.provider_name)
    ):
        identity = (
            Supplier.inn_sup == fields.provider_inn
            if fields.provider_inn
            else Supplier.normalized_name
            == normalize_company_name(fields.provider_name)
        )
        conditions.append(
            (Document.document_type == fields.document_type.value)
            & (Document.document_number == fields.document_number)
            & (Document.date == fields.date)
            & (Document.summ == fields.summa)
            & (Document.currency == fields.currency)
            & Document.supplier.has((Supplier.user_id == user_id) & identity)
        )
    if not conditions:
        return None
    return db.scalar(
        select(Document)
        .where(Document.user_id == user_id, or_(*conditions))
        .order_by(Document.id.desc())
        .limit(1)
    )


def _write(
    db: Session, doc: Document, data: DocumentData, *, editing: bool
) -> Document:
    f = data.fields
    doc.document_type = f.document_type.value
    doc.document_number = f.document_number
    doc.date = f.date
    doc.summ = f.summa
    doc.nds_percent = f.nds_percent
    doc.nds_sum = f.nds_sum
    doc.currency = f.currency
    doc.file_hash = data.file_hash
    doc.original_filename = data.original_filename
    doc.raw_text = f.raw_text
    doc.supplier = get_or_create_supplier(db, doc.user_id, f, editing=editing)
    doc.buyer = get_or_create_buyer(db, doc.user_id, f, editing=editing)
    db.add(doc)
    db.flush()
    db.refresh(doc, ["created_at", "updated_at"])
    return doc


def create_document(db: Session, user_id: int, data: DocumentData) -> Document:
    return _write(db, Document(user_id=user_id), data, editing=False)


def _for_user(user_id: int) -> Select[Document]:
    return (
        select(Document)
        .options(joinedload(Document.supplier), joinedload(Document.buyer))
        .where(Document.user_id == user_id)
    )


def get_document_for_user(
    db: Session, user_id: int, document_id: int
) -> Document | None:
    return db.scalar(_for_user(user_id).where(Document.id == document_id))


def _filtered(user_id: int, filters: DocumentFilters) -> Select[Document]:
    query = _for_user(user_id)
    if filters.document_type:
        query = query.where(Document.document_type == filters.document_type.value)
    if filters.date_from:
        query = query.where(Document.date >= filters.date_from)
    if filters.date_to:
        query = query.where(Document.date <= filters.date_to)
    if filters.inn:
        query = query.where(
            or_(
                Document.supplier.has(Supplier.inn_sup == filters.inn),
                Document.buyer.has(Buyer.inn_b == filters.inn),
            )
        )
    if filters.q:
        q = filters.q
        query = query.where(
            or_(
                Document.document_number.icontains(q, autoescape=True),
                Document.supplier.has(Supplier.name_sup.icontains(q, autoescape=True)),
                Document.buyer.has(
                    or_(
                        Buyer.buyer_company.icontains(q, autoescape=True),
                        Buyer.fio.icontains(q, autoescape=True),
                    )
                ),
            )
        )
    return query.order_by(Document.id.desc())


def list_documents_for_user(
    db: Session,
    user_id: int,
    filters: DocumentFilters,
    page: int = 1,
    limit: int = 20,
) -> tuple[list[Document], int]:
    query = _filtered(user_id, filters)
    ids = query.with_only_columns(Document.id).order_by(None).subquery()
    total = db.scalar(select(func.count()).select_from(ids)) or 0
    docs = db.scalars(query.offset((page - 1) * limit).limit(limit)).all()
    return list(docs), total


def iter_documents_for_user(
    db: Session, user_id: int, filters: DocumentFilters
) -> Iterator[Document]:
    yield from db.scalars(_filtered(user_id, filters).execution_options(yield_per=100))


def update_document_for_user(
    db: Session,
    user_id: int,
    document_id: int,
    data: DocumentData,
) -> Document | None:
    doc = get_document_for_user(db, user_id, document_id)
    return _write(db, doc, data, editing=True) if doc else None


def delete_document_for_user(db: Session, user_id: int, document_id: int) -> bool:
    doc = get_document_for_user(db, user_id, document_id)
    if doc is None:
        return False
    db.delete(doc)
    db.flush()
    return True


def get_ocr_cache(db: Session, file_hash: str) -> OcrCache | None:
    return db.get(OcrCache, file_hash)


def set_ocr_cache(db: Session, file_hash: str, ocr_payload_json: str) -> None:
    db.merge(OcrCache(file_hash=file_hash, ocr_payload_json=ocr_payload_json))
    db.flush()
