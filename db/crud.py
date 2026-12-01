from sqlalchemy.orm import Session
from sqlalchemy import select
from .models import Invoice, Buyer, Supplier
from schemas import BuyerCreate, SupplierCreate, InvoiceCreate


def get_or_create_sup(db: Session, supplier_data: SupplierCreate) -> Supplier:
    fields = supplier_data.model_dump()
    supplier = db.scalar(
        select(Supplier).filter_by(**fields).order_by(Supplier.id).limit(1)
    )
    if supplier is None:
        supplier = Supplier(**fields)
        db.add(supplier)
        db.flush()
    return supplier


def get_or_create_buyer(db: Session, buyer_data: BuyerCreate) -> Buyer:
    fields = buyer_data.model_dump()
    buyer = db.scalar(select(Buyer).filter_by(**fields).order_by(Buyer.id).limit(1))
    if buyer is None:
        buyer = Buyer(**fields)
        db.add(buyer)
        db.flush()
    return buyer


def create_invoice(db: Session, invoice_data: InvoiceCreate, user_id: int) -> Invoice:
    invoice = Invoice(**invoice_data.model_dump(), user_id=user_id)
    db.add(invoice)
    db.flush()
    return invoice
